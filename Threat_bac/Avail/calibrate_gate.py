"""Fit the gate's thresholds from labelled face crops. This does NOT train either network: it fits one
temperature scalar and reports how the per-emotion lip-reading thresholds behave. Point --data_dir at the notebook's /content/data/test
(class sub-folders Angry/Disgust/Fear/Happy/Neutral/Sad, already face-cropped).

  python calibrate_gate.py --data_dir data/test --target_recall 0.90 --out gate_config.json
  python run_video.py --config gate_config.json --source 0
"""
import argparse, os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _pkg_alias  # noqa: F401  lets the folder have any name
import numpy as np
from PIL import Image
from threat_cascade.config import CascadeConfig, EMOTION_CLASSES
from threat_cascade.gate import ThreatGate
from threat_cascade.models import load_emotion_model


def load_split(data_dir, limit=None):
    X, y = [], []
    for ci, name in enumerate(EMOTION_CLASSES):
        d = next((os.path.join(data_dir, n) for n in os.listdir(data_dir) if n.lower() == name.lower()), None)
        if d is None:
            sys.exit(f"missing class folder for {name} in {data_dir}")
        files = sorted(f for f in os.listdir(d) if f.lower().endswith((".jpg", ".jpeg", ".png", ".bmp")))[:limit]
        for f in files:
            im = Image.open(os.path.join(d, f)).convert("L").resize((96, 96), Image.NEAREST)   # == training pipeline
            X.append(np.asarray(im, np.float32)[..., None] / 255.0); y.append(ci)
    return np.stack(X), np.array(y)


def softmax_T(p, T):
    z = np.log(np.clip(p, 1e-7, 1)) / T
    z -= z.max(1, keepdims=True); q = np.exp(z)
    return q / q.sum(1, keepdims=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_dir", required=True)
    ap.add_argument("--config", default=None)
    ap.add_argument("--target_recall", type=float, default=0.90)
    ap.add_argument("--limit", type=int, default=None, help="max images per class")
    ap.add_argument("--emotion_model", default=None, help="override cfg.emotion_model (e.g. the ensemble)")
    ap.add_argument("--out", default="gate_config.json")
    a = ap.parse_args()
    cfg = CascadeConfig.load(a.config)
    if a.emotion_model: cfg.emotion_model = a.emotion_model
    model = load_emotion_model(cfg.emotion_model)
    X, y = load_split(a.data_dir, a.limit)
    P = np.concatenate([np.asarray(model(X[i:i + 32], training=False)) for i in range(0, len(X), 32)])
    print(f"{len(X)} images, accuracy {np.mean(P.argmax(1) == y):.3f}")
    print("per-class recall: " + "  ".join(f"{c} {np.mean(P[y == i].argmax(1) == i):.2f}" for i, c in enumerate(EMOTION_CLASSES) if (y == i).any()))

    # 1) temperature (one scalar) minimising NLL
    Ts = np.linspace(0.5, 4.0, 71)
    nll = [-np.mean(np.log(softmax_T(P, T)[np.arange(len(y)), y] + 1e-9)) for T in Ts]
    T = float(Ts[int(np.argmin(nll))]); cfg.temperature = T
    print(f"temperature T={T:.2f}  (NLL {nll[int(np.argmin(nll))]:.3f} vs {nll[np.argmin(abs(Ts-1))]:.3f} at T=1)")

    # 2) how the per-emotion lip-reading thresholds (config.trigger_thresholds) behave on single frames
    gate = ThreatGate(cfg)
    Q = softmax_T(P, T)
    print("\nper-emotion trigger thresholds (single frames, before smoothing):")
    for c, thr in gate.thresholds.items():
        i = EMOTION_CLASSES.index(c)
        print(f"  {c:<8} thr={thr:.2f}  fires on true {c}: {np.mean(Q[y == i, i] >= thr):.2f}   "
              f"fires on other faces: {np.mean(Q[y != i, i] >= thr):.2f}")
    pos = np.isin(y, [EMOTION_CLASSES.index(c) for c in gate.thresholds])

    # 3) episode-level simulation of the full gate (frames sampled i.i.d. => OPTIMISTIC about false alarms,
    #    because real errors are temporally correlated. Treat as a lower bound; verify on real video.)
    rng = np.random.default_rng(0); dt = cfg.emotion_stride / cfg.lip_fps
    def episodes(idx_pool, n_samples, n_ep=400):
        hits, lat = 0, []
        for _ in range(n_ep):
            g = ThreatGate(cfg); opened = None
            for k, i in enumerate(rng.choice(idx_pool, n_samples)):
                if g.update(P[i], k * dt).just_opened: opened = k * dt; break
            hits += opened is not None
            if opened is not None: lat.append(opened)
        return hits / n_ep, (float(np.median(lat)) if lat else float("nan"))
    det, lat = episodes(np.where(pos)[0], int(3.0 / dt))
    fa, _ = episodes(np.where(~pos)[0], int(60.0 / dt))
    print(f"\nsimulated gate: trigger emotion caught within 3 s: {det:.2f} (median latency {lat:.2f}s); "
          f"opens in 60 s of non-trigger faces (i.i.d., optimistic): {fa:.2f}")
    cfg.save(a.out); print("saved", a.out)


if __name__ == "__main__":
    main()
