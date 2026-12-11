"""Stage-1 decision layer. Turns noisy per-frame emotion probabilities into a stable open/closed gate."""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from .config import CascadeConfig, EMOTION_CLASSES


@dataclass
class GateState:
    open: bool
    score: float          # instantaneous trigger level: max over emotions of p / threshold (1.0 = at threshold)
    ema: float            # smoothed trigger level the gate acts on
    just_opened: bool
    just_closed: bool
    trigger: str | None = None       # emotion currently closest to (or over) its threshold
    intensity: float = 0.0           # smoothed probability of that emotion


class ThreatGate:
    """Per-emotion thresholds on smoothed probabilities -> persistence + hysteresis + hold.

    Each emotion's probability (temperature-scaled) is smoothed with an EMA. The trigger level is
    max_c ema_c / threshold_c, so 1.0 means "some emotion reached its own threshold" (e.g. Happy >= 20%,
    Angry >= 40%, Fear >= 50%). The gate opens after `min_on_samples` consecutive samples at >= 1.0 and
    closes once every emotion has stayed below `off_ratio` x its threshold for `hold_seconds`.
    Smoothing + persistence keep single-frame misclassifications from switching lip reading on."""

    def __init__(self, cfg: CascadeConfig):
        self.cfg = cfg
        thr = {c: float(v) for c, v in cfg.trigger_thresholds.items() if c in EMOTION_CLASSES and v > 0}
        self.thresholds = thr                                    # only emotions the model actually outputs
        self.thr = np.array([thr.get(c, np.inf) for c in EMOTION_CLASSES], dtype=np.float64)
        self.reset()

    def reset(self):
        self.ema_p = None
        self.ema = None
        self.open = False
        self.consec = 0
        self.last_hot = -1e9

    def scaled(self, probs) -> np.ndarray:
        """Temperature-scaled probabilities (T=1 leaves them unchanged)."""
        p = np.clip(np.asarray(probs, dtype=np.float64), 1e-7, 1.0)
        z = np.log(p) / max(self.cfg.temperature, 1e-3)
        z -= z.max()
        q = np.exp(z)
        return q / q.sum()

    def level(self, probs) -> float:
        return float((self.scaled(probs) / self.thr).max())

    def update(self, probs, t: float) -> GateState:
        c = self.cfg
        have_face = probs is not None
        q = self.scaled(probs) if have_face else np.zeros(len(EMOTION_CLASSES))   # no face -> evidence decays to 0
        self.ema_p = q if self.ema_p is None else c.ema_alpha * q + (1 - c.ema_alpha) * self.ema_p
        ratios = self.ema_p / self.thr
        k = int(np.argmax(ratios))
        self.ema = float(ratios[k])
        s = float((q / self.thr).max())
        opened = closed = False
        if not self.open:
            self.consec = self.consec + 1 if (have_face and self.ema >= 1.0) else 0
            if self.consec >= c.min_on_samples:
                self.open, opened, self.last_hot = True, True, t
        else:
            if self.ema >= c.off_ratio:
                self.last_hot = t
            elif t - self.last_hot >= c.hold_seconds:
                self.open, closed, self.consec = False, True, 0
        trig = EMOTION_CLASSES[k] if np.isfinite(self.thr[k]) else None
        return GateState(self.open, s, self.ema, opened, closed, trig, float(self.ema_p[k]))
