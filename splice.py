"""Place short vocal crossfades in shared rests or matching waveforms."""
import math
import os
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf


def splice(cfg, name, start, end):
    take = cfg["repairTakes"][name]
    if not all(type(x) in (float, int) and math.isfinite(x) for x in (start, end)):
        raise ValueError("Expected finite seconds")
    old, rate = sf.read(take["originalDry"], dtype="float32")
    new, new_rate = sf.read(take["candidateDry"], dtype="float32")
    offset = round(take["offsetSeconds"] * rate)
    if (rate != new_rate or old.ndim != 1 or new.ndim != 1 or offset < 0
            or offset + len(new) > len(old) or not np.isfinite(old).all()
            or not np.isfinite(new).all()):
        raise ValueError("Expected aligned finite mono stems at the same sample rate")
    left, right = (round(t * rate) - offset for t in (start, end))
    if not 0 <= left < right <= len(new):
        raise ValueError("Candidate must cover the requested range")
    base = old[offset:offset + len(new)]
    fade = max(2, round(rate * 0.04))
    step = max(1, round(rate * 0.01))

    def boundary(point, direction):
        if point + offset in (0, len(old)):
            return point, "song_edge"
        # Inspect the entire fade plus a guard on both sides. Limit how much
        # unrelated performance a local repair may replace automatically.
        for delta in range(0, round(2 * rate) + 1, step):
            pos = point + direction * delta
            lo, hi = sorted((pos, pos + direction * fade))
            if lo - step < 0 or hi + step > len(new):
                break
            a, b = base[lo-step:hi+step], new[lo-step:hi+step]
            peak = max(np.max(np.abs(a)), np.max(np.abs(b)))
            if peak < 0.006:
                return pos, "shared_rest"
            error = np.linalg.norm(a-b) / max(np.linalg.norm(a), np.linalg.norm(b))
            if error < 0.12:
                return pos, "matching_waveform"
        return None, "review"

    a, first = boundary(left, -1)
    b, last = boundary(right, 1)
    report = {"requested": [start, end], "boundaries": [first, last]}
    if a is None or b is None:
        return dict(report, state="needs_review")
    lo = a if first == "song_edge" else a - fade
    hi = b if last == "song_edge" else b + fade
    weight = np.ones(hi-lo, dtype="float32")
    ramp = np.linspace(0, 1, fade, dtype="float32")
    if first != "song_edge":
        weight[:fade] = ramp
    if last != "song_edge":
        weight[-fade:] = ramp[::-1]
    base[lo:hi] += weight * (new[lo:hi] - base[lo:hi])
    folder = Path(cfg["storage"]) / "repairs"
    folder.mkdir(parents=True, exist_ok=True)
    fd, path = tempfile.mkstemp(suffix=".wav", dir=folder)
    os.close(fd)
    try:
        sf.write(path, old, rate, subtype="FLOAT")
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise
    return dict(report, state="rendered", dry=path,
                replaced=[(offset+lo)/rate, (offset+hi)/rate])
