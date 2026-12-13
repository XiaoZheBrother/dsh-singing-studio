"""Safe, deterministic clip repairs. Inputs are operator-registered and never written."""
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile

import numpy as np
import soundfile as sf
from filelock import FileLock
from worker import digest, put


def seconds(value):
    if type(value) not in (float,int) or not math.isfinite(value) or value<0:
        raise ValueError("Expected non-negative finite seconds")
    return value


def read_stem(file, channels):
    value,rate=sf.read(file,dtype="float32")
    if value.ndim!=channels or (channels==2 and value.shape[1]!=2) or not np.isfinite(value).all():
        raise ValueError("Invalid channels or non-finite audio")
    if not len(value) or rate<8000:
        raise ValueError("Empty or low-rate stem")
    return value,rate


def join(dry, candidate, rate, offset, start, end, *, preserve=False):
    if offset<0 or offset+len(candidate)>len(dry):
        raise ValueError("Candidate is outside the approved stem")
    left,right=(round(seconds(t)*rate)-offset for t in (start,end))
    if not 0<=left<right<=len(candidate):
        raise ValueError("Candidate must cover the requested range")
    base=dry[offset:offset+len(candidate)]
    fade=max(2,round(rate*.04))
    step=max(1,round(rate*.01))

    def boundary(point,direction):
        if point+offset in (0,len(dry)):
            return point,"song_edge"
        for delta in range(0,round(2*rate)+1,step):
            pos=point+direction*delta
            lo,hi=sorted((pos,pos+direction*fade))
            if lo-step<0 or hi+step>len(candidate):
                break
            a,b=base[lo-step:hi+step],candidate[lo-step:hi+step]
            if max(np.max(np.abs(a)),np.max(np.abs(b)))<.006:
                return pos,"shared_rest"
            error=np.linalg.norm(a-b)/max(np.linalg.norm(a),np.linalg.norm(b))
            if error<.12:
                return pos,"matching_waveform"
        return None,"review"

    a,first=boundary(left,-1)
    b,last=boundary(right,1)
    report={"requested":[start,end],"rate":rate}
    # A retained attack is only permitted on an individually approved patch.
    # Never synthesize a boundary at the far end of a sustained syllable.
    if preserve and b is not None:
        n=round(.19*rate)
        if left<round(.08*rate) or left+n>right:
            return dict(report,state="needs_review",boundaries=["review",last],reason="short_retained_entry")
        else:
            candidate=candidate.copy()
            candidate[:left]=base[:left]
            candidate[left:left+n]=base[left:left+n]+np.linspace(0,1,n)*(
                candidate[left:left+n]-base[left:left+n])
            a,first=boundary(left-round(.03*rate),-1)
            report.update(retainedPriorEntry=start,entryBlendSeconds=n/rate)
    report.update(boundaries=[first,last])
    if a is None or b is None:
        return dict(report,state="needs_review",reason="unsafe_boundary")
    lo=a if first=="song_edge" else a-fade
    hi=b if last=="song_edge" else b+fade
    weight=np.ones(hi-lo,dtype="float32")
    ramp=np.linspace(0,1,fade,dtype="float32")
    if first!="song_edge":
        weight[:fade]=ramp
    if last!="song_edge":
        weight[-fade:]=ramp[::-1]
    changed=base[lo:hi]+weight*(candidate[lo:hi]-base[lo:hi])
    if not np.isfinite(changed).all() or np.max(np.abs(changed))>=1:
        return dict(report,state="needs_review",reason="unsafe_peak")
    base[lo:hi]=changed
    return dict(report,state="rendered",replaced=[(offset+lo)/rate,(offset+hi)/rate],
                sampleRange=[offset+lo,offset+hi],peak=float(np.max(np.abs(changed))))


def recipe(cfg,name,start=None,end=None,*,sheet=False):
    takes=cfg.get("repairTakes",{})
    if sheet:
        plan=cfg["repairSheets"][name]
        patches=plan["patches"]
        if not isinstance(patches,list) or not 1<=len(patches)<=100:
            raise ValueError("Expected 1 to 100 registered repair ranges")
    else:
        plan={}
        patches=[dict(take=name,start=seconds(start),end=seconds(end))]
    entries=[]
    files={}
    master=None
    for p in patches:
        if set(p)-{"take","start","end","retainEntrance"} or type(p.get("retainEntrance",False)) is not bool:
            raise ValueError("Invalid patch")
        take=takes[p["take"]]
        original=Path(take["originalDry"]).resolve()
        if master and original!=master:
            raise ValueError("All takes must use the same original dry recording")
        master=original
        files["originalDry"]=original
        key=p["take"]
        files["candidate/"+key]=Path(take["candidateDry"]).resolve()
        entries.append({**p,"start":seconds(p["start"]),"end":seconds(p["end"]),
                        "offset":seconds(take["offsetSeconds"])})
        if plan.get("mix"):
            files["guide/"+key]=Path(take["guide"]).resolve()
    inputs={"name":name,"sheet":sheet,"patches":entries,"algorithm":digest(__file__)}
    if plan.get("mix"):
        mix=plan["mix"]
        files.update({k:Path(mix[k]).resolve() for k in ("originalMix","backing")})
        inputs.update(preset=cfg["presets"][mix["preset"]],engine=digest(Path(__file__).with_name("engine.py")))
    inputs["inputs"]={tag:digest(path) for tag,path in files.items()}
    return inputs,files


def mix_range(inputs,files,entry,report,dry,rate,master,bed,window):
    from engine import mix_audio
    k=entry["take"]
    guide,r=read_stem(files["guide/"+k],1)
    offset=round(rate*entry["offset"])
    if rate!=r or rate!=44100 or offset+len(guide)>len(dry):
        raise ValueError("Mixing requires an aligned 44100 Hz guide")
    a,b=report["sampleRange"]
    a=max(0,a-round(.16*rate))
    b=min(len(master),b+round(.16*rate))
    n=round(.04*rate)
    if a<offset or b>offset+len(guide) or b-a<2*n or a<window:
        report.update(state="needs_review",reason="overlapping_or_short_mix_handles")
        return window
    mix=mix_audio(dry[offset:offset+len(guide)].copy(),bed[offset:offset+len(guide)].copy(),guide,inputs["preset"])
    weight=np.ones((b-a,1))
    if a>0:
        weight[:n,0]=np.linspace(0,1,n)
    if b<len(master):
        weight[-n:,0]=np.linspace(1,0,n)
    master[a:b]+=weight*(mix[a-offset:b-offset]-master[a:b])
    if not np.isfinite(master[a:b]).all() or np.max(np.abs(master[a:b]))>=1:
        report.update(state="needs_review",reason="unsafe_mix_peak")
    report.update(mixRange=[a,b])
    return b


def build(cfg,inputs,files,out):
    if sf.info(files["originalDry"]).subtype not in ("PCM_16","PCM_24","FLOAT"):
        raise ValueError("The original must be PCM16, PCM24 or float32 for lossless sample preservation")
    dry,rate=read_stem(files["originalDry"],1)
    result={"state":"rendered","patches":[],"samples":len(dry),"rate":rate}
    if "preset" in inputs:
        master,m=read_stem(files["originalMix"],2)
        bed,b=read_stem(files["backing"],2)
        if len(master)!=len(bed) or len(dry)!=len(master) or not rate==m==b:
            raise ValueError("Backing and original mix must match the dry clock")
        # Same operator-managed Python dependencies used by the song worker.
        sys.path.extend(str(p) for p in cfg.get("pythonPaths",[]) if str(p) not in sys.path)
    previous=0
    previous_mix=0
    for patch in inputs["patches"]:
        candidate,c=read_stem(files["candidate/"+patch["take"]],1)
        if rate!=c:
            raise ValueError("Mismatched source sample rate")
        report=join(dry,candidate,rate,round(patch["offset"]*rate),patch["start"],patch["end"],
                    preserve=patch.get("retainEntrance",False))
        report["take"]=patch["take"]
        result["patches"].append(report)
        if report["state"]=="rendered":
            if report["sampleRange"][0]<previous:
                report.update(state="needs_review",reason="overlap_or_unsorted_ranges")
            previous=report["sampleRange"][1]
        if report["state"]=="rendered" and "preset" in inputs:
            previous_mix=mix_range(inputs,files,patch,report,dry,rate,master,bed,previous_mix)
        if report["state"]!="rendered":
            for finished in result["patches"][:-1]:
                finished["state"]="not_applied"
            return dict(result,state="needs_review",reason=report["reason"])
    sf.write(out/"dry.wav",dry,rate,subtype="FLOAT")
    if "preset" in inputs:
        subtype=sf.info(files["originalMix"]).subtype
        if subtype not in ("PCM_16","PCM_24","FLOAT"):
            raise ValueError("Choose a PCM16, PCM24 or float WAV master")
        sf.write(out/"mix.wav",master,rate,subtype=subtype)
    return result


def repair(cfg,name,start=None,end=None,*,sheet=False):
    inputs,files=recipe(cfg,name,start,end,sheet=sheet)
    key=hashlib.sha256(json.dumps(inputs,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    storage=Path(cfg["storage"]).resolve()/"repairs"
    storage.mkdir(parents=True,exist_ok=True)
    dest=storage/key
    with FileLock(str(storage/(key+".lock")),timeout=180):
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=storage) as tmp:
                out=Path(tmp)/"candidate"
                out.mkdir()
                result=build(cfg,inputs,files,out)
                if any(digest(f)!=inputs["inputs"][tag] for tag,f in files.items()):
                    raise ValueError("Inputs changed during repair")
                result.update(repair=key,originalUnchanged=True,inputs=inputs["inputs"],
                              outputs={f.stem:digest(f) for f in out.glob("*.wav")})
                put(out/"receipt.json",result)
                out.rename(dest)
        receipt=json.loads((dest/"receipt.json").read_text("utf8"))
        expected={"dry","mix"} if "preset" in inputs else {"dry"}
        if (receipt["repair"]!=key or receipt["inputs"]!=inputs["inputs"]
                or set(receipt["outputs"])!=(expected if receipt["state"]=="rendered" else set())):
            raise ValueError("Unexpected cached repair receipt")
        for k,h in receipt["outputs"].items():
            file=dest/(k+".wav")
            if not file.is_file() or digest(file)!=h:
                raise ValueError("Cached candidate was changed. Review before trying again")
            receipt[k]=str(file)
        if any(digest(f)!=inputs["inputs"][tag] for tag,f in files.items()):
            raise ValueError("Inputs changed while checking the receipt")
        return dict(receipt,receipt=str(dest/"receipt.json"))


def splice(cfg,name,start,end):
    result=repair(cfg,name,start,end)
    return {**result, **result["patches"][0]}
