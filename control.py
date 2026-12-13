"""JSON command boundary. Only locally registered inputs are addressable."""

from pathlib import Path
import hashlib, json, math, os, re, subprocess, sys
from filelock import FileLock
from worker import put, digest

HERE = Path(__file__).resolve().parent


def encode(d):
    return json.dumps(d, sort_keys=True, ensure_ascii=False).encode()


def key(d):
    return hashlib.sha256(encode(d)).hexdigest()[:24]


def read(p):
    return json.loads(p.read_text("utf-8-sig"))


def main(config, op, args):
    required = {"repair_sheet": {"sheet"}, "repair": {"take","start","end"}}
    if op in required and (not isinstance(args,dict) or set(args)!=required[op]):
        raise ValueError("Unexpected repair arguments")
    cfg = read(config)
    root = Path(cfg["storage"])
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(cfg.get("pythonPaths", [])),
        HF_HUB_OFFLINE="1",
    )
    jobs = root / "jobs"
    versions = root / "versions"
    jobs.mkdir(parents=True, exist_ok=True)
    versions.mkdir(exist_ok=True)

    def status(folder):
        q = read(folder / "request.json")
        s = (
            read(folder / "status.json")
            if (folder / "status.json").exists()
            else {"state": "interrupted"}
        )
        if s["state"] == "done" and not (folder / "output.wav").is_file():
            s = {"state": "interrupted", "reason": "output missing"}
        if s["state"] in ("starting", "rendering", "waiting_for_gpu"):
            import psutil

            proc = (
                read(folder / "process.json")
                if (folder / "process.json").exists()
                else {}
            )
            try:
                active = (
                    abs(psutil.Process(proc["pid"]).create_time() - proc["birth"])
                    < 0.01
                )
            except (psutil.Error, KeyError):
                active = False
            if not active:
                s = {**s, "state": "interrupted"}
        return {**q, **s, "job": folder.name}

    def lookup(s):
        if (
            not isinstance(s, str)
            or not re.fullmatch("[a-f0-9]{24}", s)
            or not (jobs / s / "request.json").exists()
        ):
            raise ValueError("Unknown job")
        return jobs / s

    if op == "repair_sheet":
        from splice import repair

        return repair(cfg, args["sheet"], sheet=True)
    if op == "repair":
        from splice import splice

        return splice(cfg, args["take"], args["start"], args["end"])
    if op == "catalog":
        return {
            "songs": list(cfg.get("songs", {})),
            "repairSheets": list(cfg.get("repairSheets", {})),
            "repairTakes": list(cfg.get("repairTakes", {})),
            "voices": list(cfg.get("voices", {})),
            "presets": list(cfg.get("presets", {})),
            "jobs": [
                x.name
                for x in sorted(
                    jobs.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True
                )[:25]
                if (x / "request.json").is_file()
            ],
        }
    if op == "preview":
        song = cfg["songs"][args["song"]]
        voice = cfg["voices"][args["voice"]]
        preset = args["preset"]
        a, b = args["start"], args["end"]
        if (
            not all(type(v) in [int, float] and math.isfinite(v) for v in [a, b])
            or not 0 <= a < b
        ):
            raise ValueError("Invalid preview interval")
        sections = read(Path(song["sections"]))
        if b > sections[-1]["end"]:
            raise ValueError("Range beyond last segment")
        files = (
            [
                song[k]
                for k in ["guide", "mix", "vocals", "backing", "sections"]
                if k in song
            ]
            + [voice["config"], voice["checkpoint"], *voice["bank"]]
            + [
                str(Path(voice["embedder"]) / k)
                for k in ("config.json", "pytorch_model.bin")
            ]
        )
        recipe = dict(
            runtime=json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        str(HERE / "worker.py"),
                        "--runtime",
                        voice["applio"],
                    ],
                    env=env,
                )
            ),
            song=song,
            voice=voice,
            gains=cfg["presets"][preset],
            seed=126,
            sections=sections,
            hashes={p: digest(p) for p in files},
            engine=[digest(HERE / f) for f in ("engine.py", "worker.py")],
        )
        v = key(recipe)
        request = dict(
            mode="preview",
            song=args["song"],
            voice=args["voice"],
            preset=preset,
            version=v,
            start=a,
            end=b,
        )
    elif op == "full":
        selected = status(lookup(args["preview"]))
        if selected["mode"] != "preview" or selected["state"] != "done":
            raise ValueError("Select a completed preview job")
        v = selected["version"]
        request = {k: selected[k] for k in ("song", "voice", "version", "preset")}
        request.update(mode="full", preview=args["preview"])
    elif op in ("resume", "status"):
        folder = lookup(args["job"])
        if op == "status":
            return status(folder)
        request = read(folder / "request.json")
        v = request["version"]
    else:
        raise ValueError("Unknown operation")
    folder = jobs / key(request)
    with FileLock(str(root / "control.lock")):
        ver = versions / v
        if op == "preview" and not (ver / "recipe.json").exists():
            ver.mkdir(exist_ok=True)
            put(ver / "recipe.json", recipe)
        if read(ver / "recipe.json")["engine"] != [
            digest(HERE / f) for f in ("engine.py", "worker.py")
        ]:
            raise ValueError("Version requires the engine used for its preview")
        folder.mkdir(exist_ok=True)
        if not (folder / "request.json").exists():
            put(folder / "request.json", request)
        if (folder / "status.json").exists():
            current = status(folder)
            if current["state"] not in ("error", "interrupted") or op != "resume":
                return current
        put(folder / "status.json", {"state": "starting"})
        import psutil

        env = dict(
            os.environ,
            PYTHONPATH=os.pathsep.join(cfg.get("pythonPaths", [])),
            HF_HUB_OFFLINE="1",
        )
        with (folder / "render.log").open("ab") as log:
            child = subprocess.Popen(
                [sys.executable, str(HERE / "worker.py"), str(folder)],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                env=env,
                creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
                start_new_session=os.name != "nt",
            )
            put(
                folder / "process.json",
                {"pid": child.pid, "birth": psutil.Process(child.pid).create_time()},
            )
        return status(folder)


if __name__ == "__main__":
    try:
        print(
            json.dumps(
                main(Path(sys.argv[1]), sys.argv[2], json.load(sys.stdin)),
                ensure_ascii=True,
            )
        )
    except Exception as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
