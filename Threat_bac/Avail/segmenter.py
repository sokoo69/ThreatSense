"""Cut a stream of lip-aperture measurements into word-sized segments.
The lip model was trained on ONE word per clip, so continuous speech must be segmented first."""
from __future__ import annotations
import numpy as np


def _runs(mask):
    runs, start = [], None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append([start, i]); start = None
    if start is not None:
        runs.append([start, len(mask)])
    return runs


def activity(aperture):
    a = np.asarray(aperture, dtype=np.float64)
    ok = np.isfinite(a)
    idx = np.arange(len(a))
    a = np.interp(idx, idx[ok], a[ok])
    a = np.convolve(np.pad(a, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    w = np.lib.stride_tricks.sliding_window_view(np.pad(a, 2, mode="edge"), 5)
    return w.max(1) - w.min(1)


def segment_words(aperture, min_len=6, max_len=45, pad=2, merge_gap=4, act_floor=0.015, act_rel=0.35):
    """aperture: per-frame (inner lip gap / mouth width), NaN where no face. Returns [(start, end_exclusive)]."""
    a = np.asarray(aperture, dtype=np.float64)
    T = len(a)
    if T < min_len or np.isfinite(a).sum() < max(min_len, 0.5 * T):
        return []
    act = activity(a)
    thr = max(act_floor, act_rel * np.percentile(act, 90))
    runs = _runs(act > thr)
    merged = []
    for r in runs:
        if merged and r[0] - merged[-1][1] <= merge_gap:
            merged[-1][1] = r[1]
        else:
            merged.append(list(r))
    out = []
    for s, e in merged:
        if e - s < min_len:
            continue
        s, e = max(0, s - pad), min(T, e + pad)
        while e - s > max_len:
            lo, hi = s + min_len, min(e - min_len, s + max_len)
            cut = lo + int(np.argmin(act[lo:hi])) if hi > lo else s + max_len
            out.append((s, cut)); s = cut
        if e - s >= min_len:
            out.append((s, e))
    return out
