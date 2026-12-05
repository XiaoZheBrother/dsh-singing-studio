from pathlib import Path
from math import gcd
import json, sys
import numpy as np
import torch, parselmouth as pm
from scipy.ndimage import maximum_filter1d, gaussian_filter1d
from scipy.signal import (
    correlate,
    correlation_lags,
    resample_poly,
    butter,
    sosfilt,
    lfilter,
    fftconvolve,
)
from transformers import HubertModel, HubertConfig


def rs(x, r, s):
    d = gcd(int(r), int(s))
    return resample_poly(x, s // d, r // d).astype("float32")


def features(model, x, r):
    x = rs(x, r, 16000)
    inp = torch.from_numpy(x).cuda()[None]
    f = model(inp).last_hidden_state[0].float().cpu().numpy()
    snd = pm.Sound(x, 16000)
    pitch = snd.to_pitch_ac(0.01, 50, pitch_ceiling=1000)
    frames = np.arange(len(x) // 160) / 100
    hz = pitch.selected_array["frequency"]
    indices = np.rint((frames - pitch.x1) / 0.01).astype(int)
    ok = (indices >= 0) & (indices < len(hz))
    cont = np.zeros(len(frames), np.float32)
    cont[ok] = hz[indices[ok]]
    mel = 1127 * np.log1p(cont / 700)
    lo, hi = 1127 * np.log1p(np.array([50, 1100]) / 700)
    c = np.rint(np.clip((mel - lo) * 254 / (hi - lo) + 1, 1, 255)).astype("int64")
    return f, c, cont


from transformers import HubertModel, HubertConfig


def embedder(path):
    m = HubertModel(HubertConfig.from_pretrained(path))
    s = torch.load(path / "pytorch_model.bin", weights_only=True)
    for suffix, num in [("weight_g", "0"), ("weight_v", "1")]:
        s["encoder.pos_conv_embed.conv.parametrizations.weight.original" + num] = s.pop(
            "encoder.pos_conv_embed.conv." + suffix
        )
    s = {k: v for k, v in s.items() if k in m.state_dict()}
    m.load_state_dict(s, strict=True)
    return m.eval().cuda()


def env(x):
    n = len(x) // 441
    return np.sqrt(np.mean(x[: n * 441].reshape(n, 441) ** 2, 1))


@torch.inference_mode()
def load(cfg):
    from rvc.lib.algorithm.synthesizers import Synthesizer

    torch.manual_seed(126)
    torch.set_num_threads(3)
    model = embedder(Path(cfg["embedder"]))
    config = json.loads(Path(cfg["config"]).read_text())
    net = (
        Synthesizer(
            1025, 32, **{**config["model"], "spk_embed_dim": 1}, sr=40000, use_f0=True
        )
        .cuda()
        .eval()
    )
    cp = Path(cfg["checkpoint"])
    state = torch.load(cp, map_location="cpu", weights_only=True)
    missing, unexpected = net.load_state_dict(state["weight"], strict=False)
    assert all(k.startswith("enc_q.") for k in missing) and not unexpected, (
        missing,
        unexpected,
    )
    bank = torch.from_numpy(
        np.concatenate([np.load(p) for p in map(Path, cfg["bank"])])
    ).cuda()
    return model, net, bank


@torch.inference_mode()
def convert(models, guide, sections, j):
    model, net, bank = models
    r = 44100
    N = len(guide)
    seg = sections[j]
    s0, s1 = seg["start"], seg["end"]
    start = max(0, s0 - 0.18)
    end = min(N / r, s1 + 0.18)
    ia, ib = round(start * r), round(end * r)
    first = max(0, ia - r)
    last = min(len(guide), ib + r)
    padded = np.pad(guide[first:last], (r // 2, r // 2), mode="reflect")
    f, c, h = features(model, padded, r)
    v = torch.from_numpy(f).cuda()
    near = []
    for u in v.split(128):
        dist, idx = torch.cdist(u, bank).topk(8, largest=False)
        ws = dist.clamp(min=0.001).pow(-4)
        near.append((bank[idx] * (ws / ws.sum(1, keepdim=True))[:, :, None]).sum(1))
    v = 0.65 * v + 0.35 * torch.cat(near)
    v = v.repeat_interleave(2, 0)
    n = min(len(c), len(v))
    tt = lambda z: torch.from_numpy(z[:n]).cuda()[None]
    y = (
        net.infer(
            v[None, :n],
            torch.LongTensor([n]).cuda(),
            tt(c),
            tt(h),
            torch.LongTensor([0]).cuda(),
        )[0][0, 0]
        .float()
        .cpu()
        .numpy()
    )
    y = rs(y, 40000, r)
    a = ia - first + r // 2
    rv = np.pad(y, (0, r))[a : a + ib - ia]
    g = guide[ia:ib]
    ev, eg = env(rv), env(g)
    v1, v2 = [np.log(np.maximum(v, 0.001)) for v in (ev, eg)]
    lag = correlation_lags(len(v1), len(v2))
    ok = abs(lag) <= 12
    shift = int(lag[ok][np.argmax(correlate(v1 - v1.mean(), v2 - v2.mean())[ok])]) * 441
    rv = np.pad(rv[max(0, shift) :], (max(0, -shift), r))[: len(g)]
    rv *= np.interp(
        np.arange(len(rv)),
        np.arange(len(eg)) * 441 + 220,
        gaussian_filter1d(
            np.clip((maximum_filter1d(eg, 25) - 0.0018) / 0.004, 0, 1), 5
        ),
    )
    weight = np.ones(len(rv))
    ts = np.arange(ia, ib) / r
    if j:
        weight *= np.sin(np.pi / 2 * np.clip((ts - s0 + 0.18) / 0.36, 0, 1)) ** 2
    if j < len(sections) - 1:
        weight *= np.sin(np.pi / 2 * np.clip((s1 + 0.18 - ts) / 0.36, 0, 1)) ** 2
    return ia, ib, rv, weight


def mix_audio(v, bed, guide, gains):
    r = 44100
    v *= gains["dry"]
    bed *= gains["bed"]
    v = sosfilt(butter(2, 54, fs=r, btype="highpass", output="sos"), v)
    w = 2 * np.pi * 230 / r
    alpha = np.sin(w) / 1.8

    def bell(g):
        a = 10 ** (g / 40)
        return lfilter(
            [1 + alpha * a, -2 * np.cos(w), 1 - alpha * a],
            [1 + alpha / a, -2 * np.cos(w), 1 - alpha / a],
            v,
        )

    p = pm.Sound(guide, r).to_pitch_ac(0.02, 65, pitch_ceiling=850)
    hz = p.selected_array["frequency"]
    valid = (hz > 0) & (p.selected_array["strength"] > 0.7)
    mix = (
        np.interp(p.xs(), p.xs()[valid], np.clip((hz[valid] - 185) / 100, 0, 1))
        if valid.any()
        else np.zeros_like(hz)
    )
    blend = np.interp(np.arange(len(v)) / r, p.xs(), gaussian_filter1d(mix, 15))
    v = bell(-2) * (1 - blend) + bell(-1) * blend
    fr = 441
    z = np.pad(v, (0, (-len(v)) % fr))
    db = 10 * np.log10(1e-10 + np.mean(z.reshape(-1, fr) ** 2, 1))
    active = db > (np.percentile(db[db > -49], 15) if np.any(db > -49) else -49) - 8
    ref = gains.get("median", np.median(db[db > -42]) if np.any(db > -42) else -42)
    lift = np.clip((ref - db) * 0.21, -1.8, 1.6) * active
    v *= 10 ** (
        np.interp(
            np.arange(len(v)),
            np.arange(len(db)) * fr + fr / 2,
            gaussian_filter1d(lift, 4),
        )
        / 20
    )
    wet = []
    for dn in [[19, 33, 49, 72], [23, 39, 57, 77]]:
        ir = np.zeros(round(0.14 * r))
        ir[0] = 1
        for delay, k in zip(dn, [0.052, -0.033, 0.025, 0.014]):
            ir[round(delay * r / 1000)] = k
        wet.append(fftconvolve(v, ir)[: len(v)])
    vox = np.asarray(wet).T
    vox *= gains["wet"]
    mix = bed + vox
    mix *= gains["master"]
    return mix
