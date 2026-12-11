"""The threshold cascade. Cheap always-on stage (face + emotion) gates the expensive stage (word-level lip reading)."""
from __future__ import annotations
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import numpy as np
from .config import CascadeConfig, EMOTION_CLASSES
from .decode import LexiconCTC
from .face import FaceDetector, MouthLocator, emotion_input, make_ring_item, RingItem
from .gate import ThreatGate
from .lip import LipStage, WordResult
from .models import check_class_order, load_emotion_model, load_lip_model, load_vocab, load_lexicon


@dataclass
class FrameResult:
    t: float
    box: tuple | None = None
    probs: np.ndarray | None = None
    label: str | None = None
    score: float = 0.0
    ema: float = 0.0
    gate_open: bool = False
    opened: bool = False
    closed: bool = False
    words: list = field(default_factory=list)       # [WordResult] finished since the previous frame
    faces: list = field(default_factory=list)       # [(box, label, prob)] every face on screen (index 0 = lip-read face)
    trigger: str | None = None                      # emotion closest to / over its lip-reading threshold
    intensity: float = 0.0                          # its smoothed probability


class ThreatCascade:
    def __init__(self, cfg: CascadeConfig | None = None):
        self.cfg = cfg or CascadeConfig()
        c = self.cfg
        self.detector = FaceDetector(c.assets_dir, c.face_conf)
        check_class_order(c.emotion_model, EMOTION_CLASSES)
        self.emotion = load_emotion_model(c.emotion_model)
        self.gate = ThreatGate(c)
        lip_model = load_lip_model(c.lip_weights, c.lip_frames, *c.lip_hw)
        vocab = load_vocab(c.vocab_path)
        blank = lip_model.output_shape[-1] + c.blank_index if c.blank_index < 0 else c.blank_index
        self.lip = LipStage(c, lip_model, LexiconCTC(load_lexicon(c.lexicon_path), vocab, blank), vocab, MouthLocator(c.assets_dir))
        self.ring: deque[RingItem] = deque()
        self.n = 0
        self._next_lip_t = None
        self._want_final = False
        self._pool = ThreadPoolExecutor(1) if c.async_lip else None
        self._future = None
        self._ready: list = []
        self._box_ema = None
        self._trig = (None, 0.0)                      # (emotion, smoothed prob) from the last gate update
        self._face_labels: list = []                # [(centre_x, centre_y, label, prob)] from the last emotion pass
        self._warm()

    def _warm(self):
        self.emotion(np.zeros((1, 96, 96, 1), np.float32), training=False)
        self.lip.model(np.zeros((1, self.cfg.lip_frames, *self.cfg.lip_hw, 1), np.float32), training=False)

    # ------------------------------------------------------------------------------------
    def process(self, frame_bgr: np.ndarray, t: float) -> FrameResult:
        c = self.cfg
        res = FrameResult(t=t)
        self._harvest(res)

        # (1) always on, cheap: face box + rolling look-back buffer of face crops.
        boxes = self.detector.detect_all(frame_bgr, c.max_faces)
        raw = boxes[0] if boxes else None
        res.box = raw
        if raw is None:
            self.ring.append(RingItem(t, None, None)); self._box_ema = None
        else:
            b = np.array(raw, dtype=np.float64)
            self._box_ema = b if self._box_ema is None else 0.5 * b + 0.5 * self._box_ema
            self.ring.append(make_ring_item(frame_bgr, tuple(int(v) for v in self._box_ema), t))
        while self.ring and self.ring[0].t < t - c.ring_seconds:
            self.ring.popleft()

        # (2) emotion CNN on every Nth frame -> temporal gate.
        if self.n % c.emotion_stride == 0:
            probs, labels = None, []
            xs = [(b, emotion_input(frame_bgr, b, c.face_margin)) for b in boxes]
            xs = [(b, x) for b, x in xs if x is not None]
            if xs:
                P = np.asarray(self.emotion(np.concatenate([x for _, x in xs]), training=False))
                for (b, _), p in zip(xs, P):
                    k = int(np.argmax(p))
                    labels.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, EMOTION_CLASSES[k], float(p[k])))
                if xs[0][0] is raw:
                    probs = P[0]
            self._face_labels = labels
            gs = self.gate.update(probs, t)
            self._trig = (gs.trigger, gs.intensity)
            res.probs, res.score, res.ema = probs, gs.score, gs.ema
            res.label = EMOTION_CLASSES[int(np.argmax(probs))] if probs is not None else None
            res.opened, res.closed = gs.just_opened, gs.just_closed
            if gs.just_opened:
                self._next_lip_t = t                         # scan the look-back buffer immediately
            if gs.just_closed:
                self._next_lip_t, self._want_final = None, True
        else:
            res.ema = self.gate.ema or 0.0
        res.gate_open = self.gate.open
        res.trigger, res.intensity = self._trig
        res.faces = [(b, *self._label_for(b)) for b in boxes]

        # (3) gate open -> periodically scan the buffer for finished words; one last scan after it closes.
        if not self._busy():
            if self._want_final:
                self._launch(final=True); self._want_final = False
            elif self.gate.open and self._next_lip_t is not None and t >= self._next_lip_t:
                self._launch(final=False); self._next_lip_t = t + c.lip_interval
        self.n += 1
        return res

    def _label_for(self, box):
        """Emotion from the latest emotion pass for the face nearest to `box` (emotions run every Nth frame)."""
        cx, cy, w = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, box[2] - box[0]
        best = min(self._face_labels, key=lambda f: (f[0] - cx) ** 2 + (f[1] - cy) ** 2, default=None)
        if best is None or (best[0] - cx) ** 2 + (best[1] - cy) ** 2 > (0.6 * w) ** 2:
            return None, 0.0
        return best[2], best[3]

    # ------------------------------------------------------------------------------------
    def _launch(self, final: bool):
        snap = list(self.ring)
        if self._pool:
            self._future = self._pool.submit(self.lip.process, snap, final)
        else:
            self._ready = self.lip.process(snap, final)

    def _busy(self):
        return self._future is not None and not self._future.done()

    def _harvest(self, res: FrameResult):
        if self._ready:
            res.words, self._ready = self._ready, []
        elif self._future is not None and self._future.done():
            res.words, self._future = self._future.result(), None

    def close(self) -> list:
        if self._future is not None:
            r = self._future.result(); self._future = None
            return r
        return []
