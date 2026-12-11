"""Pure-logic tests for the temporal gate (no models needed).  Run: python tests/test_gate.py"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import _pkg_alias  # noqa: F401  lets the folder have any name
import numpy as np
from threat_cascade.config import CascadeConfig
from threat_cascade.gate import ThreatGate

CALM  = np.array([.02, .01, .02, .15, .75, .05])
ANGRY = np.array([.80, .05, .05, .02, .06, .02])
rng = np.random.default_rng(0)


def run(gate, seq, dt=0.12):
    return [gate.update(p, i * dt) for i, p in enumerate(seq)]


def test_calm_never_opens():
    g = ThreatGate(CascadeConfig())
    assert not any(s.open for s in run(g, [CALM] * 200))


def test_sustained_anger_opens_and_closes_with_hold():
    g = ThreatGate(CascadeConfig())
    st = run(g, [CALM] * 10 + [ANGRY] * 30 + [CALM] * 60)
    assert any(s.just_opened for s in st) and any(s.just_closed for s in st)
    first_open = next(i for i, s in enumerate(st) if s.just_opened)
    assert 10 <= first_open <= 20                     # reacts within ~1 s of onset, not before
    close = next(i for i, s in enumerate(st) if s.just_closed)
    assert close > 10 + 30 + 5                        # hold keeps it open after anger stops


def test_single_frame_blip_is_ignored():
    g = ThreatGate(CascadeConfig())
    assert not any(s.open for s in run(g, [CALM] * 20 + [ANGRY] + [CALM] * 20))


def test_noisy_per_frame_errors_rarely_fire():
    """Mimic the real model: 6% independent per-frame false 'threat' on calm faces over ~12 s."""
    opens = 0
    for _ in range(200):
        g = ThreatGate(CascadeConfig())
        seq = [ANGRY if rng.random() < 0.06 else CALM for _ in range(100)]
        opens += any(s.just_opened for s in run(g, seq))
    assert opens / 200 < 0.05, opens / 200


def test_no_face_never_opens():
    g = ThreatGate(CascadeConfig())
    assert not any(s.open for s in run(g, [None] * 50))


def _with(emotion, p):
    """Probability vector with `p` on one emotion and the rest on Neutral (never a trigger)."""
    from threat_cascade.config import EMOTION_CLASSES
    v = np.zeros(len(EMOTION_CLASSES)); v[EMOTION_CLASSES.index(emotion)] = p; v[EMOTION_CLASSES.index("Neutral")] = 1 - p
    return v


def test_per_emotion_thresholds():
    """Happy 20 %, Sad/Angry/Disgust 40 %, Fear 50 % switch lip reading on; just below does not."""
    for emotion, thr in [("Happy", .20), ("Sad", .40), ("Angry", .40), ("Disgust", .40), ("Fear", .50)]:
        below = run(ThreatGate(CascadeConfig()), [_with(emotion, thr - .03)] * 40)
        above = run(ThreatGate(CascadeConfig()), [_with(emotion, thr + .03)] * 40)
        assert not any(s.open for s in below), (emotion, "opened below threshold")
        assert any(s.just_opened for s in above), (emotion, "did not open above threshold")
        assert above[-1].trigger == emotion, (emotion, above[-1].trigger)


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("PASS", k)
