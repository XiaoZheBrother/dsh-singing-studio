"""Detached local render worker. Completed segments are atomically reusable."""

import hashlib, json, os, sys, traceback
from pathlib import Path
import time


def put(path, data):
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    for attempt in range(25):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 24:
                raise
            time.sleep(0.04)


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def runtime_signature(applio):
    from importlib import metadata

    packages = {}
    for name in (
        "torch",
        "transformers",
        "numpy",
        "scipy",
        "soundfile",
        "praat-parselmouth",
    ):
        package = metadata.distribution(name)
        packages[name] = [package.version, str(package.locate_file(""))]
    sources = hashlib.sha256()
    root = Path(applio)
    for source in sorted((root / "rvc").rglob("*.py")):
        sources.update(str(source.relative_to(root)).encode())
        sources.update(digest(source).encode())
    return {
        "python": sys.executable,
        "version": sys.version,
        "extra": os.environ.get("PYTHONPATH", ""),
        "packages": packages,
        "applio": sources.hexdigest(),
    }


def update(folder, state, **info):
    put(folder / "status.json", dict(state=state, updated=time.time(), **info))


def work(folder):
    import soundfile as sf
    import numpy as np

    job = json.loads((folder / "request.json").read_text("utf8"))
    version = folder.parents[1] / "versions" / job["version"]
    recipe = json.loads((version / "recipe.json").read_text("utf8"))
    cfg = recipe["voice"]
    if recipe["runtime"] != runtime_signature(cfg["applio"]) or recipe["engine"] != [
        digest(Path(__file__).with_name(f)) for f in ("engine.py", "worker.py")
    ]:
        raise ValueError("The render runtime changed; create a new preview")
    song = recipe["song"]
    for path, expected in recipe["hashes"].items():
        if digest(path) != expected:
            raise ValueError("Local input changed: " + path)
    sys.path.insert(0, cfg["applio"])
    from engine import load, convert, mix_audio
    import torch

    r = 44100

    def read(path):
        arr, sr = sf.read(path, dtype="float32")
        if sr != r or not np.isfinite(arr).all():
            raise ValueError("Expected finite 44.1 kHz source")
        return arr

    guide = read(song["guide"])
    if guide.ndim != 1:
        raise ValueError("Guide must be mono")
    bed = (
        read(song["backing"])
        if "backing" in song
        else read(song["mix"]) - read(song["vocals"])
    )
    if bed.ndim == 1:
        bed = np.column_stack([bed, bed])
    if bed.shape != (len(guide), 2):
        raise ValueError("Backing and guide must share a timeline")
    sections = recipe["sections"]
    spans = [(round(s["start"] * r), round(s["end"] * r)) for s in sections]
    if (
        not spans
        or spans[0][0] != 0
        or spans[-1][1] != len(guide)
        or any(b <= a or (i and a != spans[i - 1][1]) for i, (a, b) in enumerate(spans))
    ):
        raise ValueError("Invalid segment timeline")
    lo, hi = (
        (0, len(guide))
        if job["mode"] == "full"
        else (round(job["start"] * r), round(job["end"] * r))
    )
    if not 0 <= lo < hi <= len(guide):
        raise ValueError("Preview outside song")
    wanted = [i for i, (a, b) in enumerate(spans) if a < hi and b > lo]
    cache = version / "segments"
    cache.mkdir(exist_ok=True)
    models = None

    def dry(j):
        nonlocal models
        f = cache / f"dry-{j}.npz"
        if not f.exists():
            if models is None:
                models = load(cfg)
            if j:
                torch.manual_seed(recipe["seed"] + j)
            a, b, v, w = convert(models, guide, sections, j)
            with f.with_suffix(".tmp").open("wb") as out:
                np.savez(out, a=a, b=b, v=v, w=w)
            os.replace(f.with_suffix(".tmp"), f)
        return np.load(f, allow_pickle=False)

    def master(i):
        path = cache / f"mix-{i}.wav"
        if path.exists():
            return path
        a, b = spans[i]
        left = max(0, a - r)
        right = min(len(guide), b + r)
        vox = np.zeros(right - left)
        weights = np.zeros(right - left)
        for j, (sa, sb) in enumerate(spans):
            if sb + 0.18 * r <= left or sa - 0.18 * r >= right:
                continue
            with dry(j) as data:
                ia, ib = int(data["a"]), int(data["b"])
                start = max(left, ia)
                end = min(right, ib)
                if end <= start:
                    continue
                dst = slice(start - left, end - left)
                src = slice(start - ia, end - ia)
                vox[dst] += data["v"][src] * data["w"][src]
                weights[dst] += data["w"][src]
        if weights.min() < 0.99:
            raise ValueError("Gap in synthesized vocal")
        mixed = mix_audio(
            (vox / weights).astype("float32"),
            bed[left:right].copy(),
            guide[left:right],
            recipe["gains"],
        )
        if not np.isfinite(mixed).all():
            raise ValueError("Invalid samples")
        tmp = path.with_suffix(".tmp")
        sf.write(tmp, mixed[a - left : b - left], r, format="WAV", subtype="PCM_24")
        os.replace(tmp, path)
        return path

    tmp = folder / "output.tmp"
    out = folder / "output.wav"
    with sf.SoundFile(
        tmp, mode="w", samplerate=r, channels=2, format="WAV", subtype="PCM_24"
    ) as target:
        for count, i in enumerate(wanted):
            update(
                folder, "rendering", completed=count, total=len(wanted), segment=i + 1
            )
            with sf.SoundFile(master(i)) as f:
                a, b = spans[i]
                f.seek(max(0, lo - a))
                target.write(f.read(min(b, hi) - max(a, lo), dtype="int32"))
    os.replace(tmp, out)
    update(
        folder,
        "done",
        completed=len(wanted),
        total=len(wanted),
        output=str(out),
        seconds=(hi - lo) / r,
    )


if __name__ == "__main__":
    if sys.argv[1] == "--runtime":
        print(json.dumps(runtime_signature(sys.argv[2])))
        sys.exit(0)
    from filelock import FileLock

    folder = Path(sys.argv[1])
    with FileLock(str(folder / "worker.lock")):
        if (folder / "output.wav").is_file() and json.loads(
            (folder / "status.json").read_text()
        )["state"] == "done":
            sys.exit()
        try:
            update(folder, "waiting_for_gpu")
            with FileLock(str(folder.parents[1] / "gpu.lock")):
                work(folder)
        except Exception as e:
            update(folder, "error", error=str(e))
            traceback.print_exc()
            sys.exit(1)
