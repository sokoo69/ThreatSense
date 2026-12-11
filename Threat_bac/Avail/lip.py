"""Stage 2: word-level lip reading.  Segment mouth motion into words -> training-faithful clip -> LipNet ->
exhaustive lexicon CTC scoring -> posterior-based confidence."""
from __future__ import annotations
import time
from dataclasses import dataclass, field
import cv2
import numpy as np
from .config import CascadeConfig
from .face import HaarMouthBox
from .segmenter import segment_words


@dataclass
class WordResult:
    status: str                  # ok | uncertain | rejected
    word: str = ""               # best lexicon word ("" when rejected)
    translation: str = ""
    posterior: float = 0.0       # P(best word | clip) under the lexicon
    gap: float = 0.0             # nats by which the best word is worse than the best free-form reading (OOV hint)
    top: list = field(default_factory=list)       # [(word, english, posterior)]
    greedy: str = ""             # unconstrained greedy CTC text, for transparency
    n_frames: int = 0
    t0: float = 0.0
    t1: float = 0.0
    reason: str = ""
    latency_ms: float = 0.0
    info: dict = field(default_factory=dict)


def greedy_ctc_text(probs, blank, vocab):
    ids, prev, out = probs.argmax(-1), None, []
    for i in ids:
        if i != prev and i != blank and i < len(vocab) and vocab[i]:
            out.append(vocab[i])
        prev = i
    return "".join(out)


class WordFrontend:
    """Builds the exact tensor the model was trained on: (45,50,100,1), per-frame z-score, zero-padded at the end."""
    def __init__(self, cfg: CascadeConfig):
        self.cfg, self.haar = cfg, HaarMouthBox(cfg.crop_recipe)

    def word_clip(self, items):
        c = self.cfg
        H, W = c.lip_hw
        items = items[:c.lip_frames]
        good = [it for it in items if it is not None and it.crop is not None]
        if not good:
            return None, "face_missing"
        probe = [good[i] for i in np.linspace(0, len(good) - 1, min(7, len(good))).round().astype(int)]
        boxes = [b for b in (self.haar.face_box(it.crop, it.rect) for it in probe) if b is not None]
        if not boxes:
            boxes = [it.rect for it in probe if it.rect is not None]
        if not boxes:
            return None, "mouth_box_failed"
        face = np.median(np.array(boxes, dtype=np.float64), axis=0)
        mx1, my1, mx2, my2 = self.haar.mouth_box(face, good[0].crop.shape)
        if mx2 - mx1 < 10 or my2 - my1 < 10:
            return None, "mouth_box_failed"
        out, last = np.zeros((c.lip_frames, H, W, 1), np.float32), good[0]
        for k, it in enumerate(items):
            it = it if (it is not None and it.crop is not None) else last
            last = it
            roi = cv2.resize(it.crop[my1:my2, mx1:mx2], (W, H), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            if c.norm == "per_frame":
                out[k, :, :, 0] = (gray - np.mean(gray)) / (np.std(gray) + 1e-6)
            elif c.norm == "unit":
                out[k, :, :, 0] = gray / 255.0
            else:
                out[k, :, :, 0] = gray            # per_clip handled below
        if c.norm == "per_clip":
            n = len(items); out[:n] = (out[:n] - out[:n].mean()) / (out[:n].std() + 1e-6)
        return out, ""


class LipStage:
    def __init__(self, cfg: CascadeConfig, model, decoder, vocab, locator):
        self.cfg, self.model, self.dec, self.vocab, self.loc = cfg, model, decoder, vocab, locator
        self.front = WordFrontend(cfg)
        self.blank = decoder.blank
        self.last_end_t = -1e9                      # words ending before this were already reported

    # -------------------------------------------------------------------------------------
    def _grid(self, items):
        fps = self.cfg.lip_fps
        times = np.array([it.t for it in items])
        K = int((times[-1] - times[0]) * fps) + 1
        tg = times[-1] - (K - 1 - np.arange(K)) / fps
        j = np.clip(np.searchsorted(times, tg), 1, len(times) - 1)
        j = np.where(np.abs(times[j - 1] - tg) <= np.abs(times[j] - tg), j - 1, j)
        return [items[k] for k in j], tg

    def _locate(self, it):
        if not it.loc_done:
            it.loc = self.loc.locate(it.crop, it.rect) if it.crop is not None else None
            it.loc_done = True
        return it.loc

    def process(self, items, final=False):
        """items: ring-buffer snapshot (time ordered). Returns [WordResult] for words completed since last call."""
        c = self.cfg
        if len(items) < c.seg_min_frames + 2:
            return []
        grid, tg = self._grid(items)
        locs = [self._locate(it) for it in grid]
        ap = np.array([l["aperture"] if l else np.nan for l in locs])
        segs = segment_words(ap, c.seg_min_frames, c.seg_max_frames, c.seg_pad, c.seg_merge_gap, c.seg_act_floor, c.seg_act_rel)
        K, guard = len(grid), c.seg_merge_gap + c.seg_pad + 1
        full = (tg[-1] - tg[0]) >= 0.9 * c.ring_seconds
        todo = []
        for s, e in segs:
            if not final and e > K - guard:       # word may still be in progress
                continue
            if s == 0 and full:                   # cut off by the start of the buffer
                continue
            if tg[s] <= self.last_end_t:          # already reported
                continue
            todo.append((s, e))
        results, clips, meta = [], [], []
        for s, e in todo:
            tic = time.perf_counter()
            seg_items, seg_locs = grid[s:e], locs[s:e]
            self.last_end_t = max(self.last_end_t, tg[e - 1])
            ok = np.array([l is not None for l in seg_locs])
            base = dict(t0=float(tg[s]), t1=float(tg[e - 1]), n_frames=e - s)
            if ok.mean() < c.min_face_frac:
                results.append(WordResult("rejected", reason="face_missing", **base)); continue
            yaw = float(np.median([l["yaw"] for l in seg_locs if l]))
            mpx = float(np.median([l["w"] * it.side / it.crop.shape[0] for l, it in zip(seg_locs, seg_items) if l]))
            seg_ap = ap[s:e][np.isfinite(ap[s:e])]
            span = float(seg_ap.max() - seg_ap.min()) if seg_ap.size else 0.0
            # mouth movement during the word, 0..1 (an aperture swing of 0.4 x mouth width counts as full)
            info = {"yaw": round(yaw, 3), "mouth_px": round(mpx, 1), "amplitude": round(min(1.0, span / 0.4), 3)}
            if yaw > c.max_yaw:
                results.append(WordResult("rejected", reason="head_turned", info=info, **base)); continue
            if mpx < c.min_mouth_px:
                results.append(WordResult("rejected", reason="mouth_too_small", info=info, **base)); continue
            clip, why = self.front.word_clip(seg_items)
            if clip is None:
                results.append(WordResult("rejected", reason=why, info=info, **base)); continue
            clips.append(clip); meta.append((base, info, tic))
        if clips:
            P = np.asarray(self.model(np.stack(clips), training=False))
            for probs, (base, info, tic) in zip(P, meta):
                d = self.dec.decode(probs, c.lip_top_k, c.lip_temperature)
                best = d["top"][0]
                status = "ok" if (d["posterior"] >= c.lip_min_post and d["gap"] <= c.lip_max_gap) else "uncertain"
                results.append(WordResult(status, best[0], best[1], d["posterior"], d["gap"], d["top"],
                                          greedy_ctc_text(probs, self.blank, self.vocab), info=info,
                                          latency_ms=(time.perf_counter() - tic) * 1e3, **base))
        results.sort(key=lambda r: r.t0)
        return results
