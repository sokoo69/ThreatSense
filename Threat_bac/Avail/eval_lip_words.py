"""Measure the lip stage on YOUR data, through the exact deployment path - no training involved.

  python eval_lip_words.py --dataset D:/LipBengal/Dataset --speakers s81-s100 --n 400

* Speakers s81-s100 exist in your Dataset but were NOT in the 80-speaker training run (s1-s80), so this is the
  honest unseen-speaker number your current reports do not contain.
* Runs two pipelines on the same clips:  'train'  = your 03_train_80speakers.py preprocessing, bit for bit;
  'deploy' = what the cascade does (face detector -> face-centred crop -> Haar mouth box).  If deploy ~= train,
  the cascade front-end is faithful; if not, tune --recipe / crop settings before trusting live results.
* Prints top-1 / top-5 accuracy of the exhaustive lexicon decoder, greedy exact-match, and an accuracy-vs-coverage
  table that tells you which `lip_min_post` to use.
"""
import argparse, os, sys, random, glob, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _pkg_alias  # noqa: F401  lets the folder have any name
import cv2, numpy as np
from threat_cascade.config import CascadeConfig, CROP_RECIPES
from threat_cascade.decode import LexiconCTC
from threat_cascade.face import FaceDetector, RingItem, make_ring_item
from threat_cascade.lip import WordFrontend, greedy_ctc_text
from threat_cascade.models import load_lip_model, load_vocab, load_lexicon

NUKTA = {"\u09a1\u09bc": "\u09dc", "\u09a2\u09bc": "\u09dd", "\u09af\u09bc": "\u09df"}


def variants(w, vocab):
    v1 = w.replace("\u09bc", "")
    v2 = w
    for a, b in NUKTA.items(): v2 = v2.replace(a, b)
    return {"".join(c for c in v if c in vocab) for v in (v1, v2)} - {""}


def read_frames(folder, limit=45):
    fs = sorted(f for f in os.listdir(folder) if f.lower().endswith((".png", ".jpg", ".jpeg")))[:limit]
    return [cv2.imdecode(np.fromfile(os.path.join(folder, f), np.uint8), cv2.IMREAD_COLOR) for f in fs]


def train_clip(frames, box, cfg):
    mx1, my1, mx2, my2 = box
    out = np.zeros((cfg.lip_frames, *cfg.lip_hw, 1), np.float32)
    for k, im in enumerate(frames):
        g = cv2.cvtColor(cv2.resize(im[my1:my2, mx1:mx2], (cfg.lip_hw[1], cfg.lip_hw[0]), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        out[k, :, :, 0] = (g - np.mean(g)) / (np.std(g) + 1e-6)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True); ap.add_argument("--speakers", default="s81-s100")
    ap.add_argument("--n", type=int, default=300); ap.add_argument("--config", default=None)
    ap.add_argument("--seed", type=int, default=0); ap.add_argument("--pipelines", default="train,deploy")
    a = ap.parse_args()
    cfg = CascadeConfig.load(a.config)
    vocab = load_vocab(cfg.vocab_path); lex = load_lexicon(cfg.lexicon_path)
    model = load_lip_model(cfg.lip_weights, cfg.lip_frames, *cfg.lip_hw)
    dec = LexiconCTC(lex, vocab, model.output_shape[-1] - 1)
    key = {v: i for i, e in enumerate(lex) for v in e["variants"]}
    if "-" in a.speakers and "," not in a.speakers:
        lo, hi = (int(x.lstrip("s")) for x in a.speakers.split("-")); spk = [f"s{i}" for i in range(lo, hi + 1)]
    else:
        spk = a.speakers.split(",")
    samples = []
    for s in spk:
        d = os.path.join(a.dataset, s)
        if os.path.isdir(d):
            samples += [(s, w, os.path.join(d, w)) for w in os.listdir(d) if os.path.isdir(os.path.join(d, w))]
    random.Random(a.seed).shuffle(samples)
    rows = []
    for s, w, p in samples:
        v = variants(w, set(vocab))
        idx = next((key[x] for x in v if x in key), None)
        if idx is not None: rows.append((s, p, idx))
        if len(rows) >= a.n: break
    print(f"{len(rows)} labelled clips from {len(spk)} speakers (skipped {len(samples) - len(rows) if len(rows) < a.n else 0} unmatched labels)")

    haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    det, front, spk_box = FaceDetector(cfg.assets_dir, cfg.face_conf), WordFrontend(cfg), {}
    x0, x1, y0, y1 = CROP_RECIPES[cfg.crop_recipe]
    for pipe in a.pipelines.split(","):
        clips, idxs = [], []
        for s, p, idx in rows:
            fr = read_frames(p)
            if not fr or fr[0] is None: continue
            if pipe == "train":
                if s not in spk_box:   # exactly as 03_train_80speakers.py: Haar on the middle frame, cached per speaker
                    g = cv2.cvtColor(fr[len(fr) // 2], cv2.COLOR_BGR2GRAY)
                    f = haar.detectMultiScale(g, 1.1, 4, minSize=(60, 60))
                    if len(f) == 0: spk_box[s] = None
                    else:
                        fx, fy, fw, fh = max(f, key=lambda b: b[2] * b[3]); H, W = g.shape
                        spk_box[s] = (max(0, int(fx + x0 * fw)), max(0, int(fy + y0 * fh)), min(W, int(fx + x1 * fw)), min(H, int(fy + y1 * fh)))
                if spk_box[s] is None: continue
                clips.append(train_clip(fr, spk_box[s], cfg))
            else:
                items = []
                for i, im in enumerate(fr):
                    b = det.detect(im)
                    items.append(make_ring_item(im, b, i / cfg.lip_fps) if b else RingItem(i / cfg.lip_fps, None, None))
                clip, why = front.word_clip(items)
                if clip is None: continue
                clips.append(clip)
            idxs.append(idx)
        if not clips:
            print(f"[{pipe}] no usable clips"); continue
        P = np.concatenate([np.asarray(model(np.stack(clips[i:i + 8]), training=False)) for i in range(0, len(clips), 8)])
        top1 = top5 = greedy = 0; recs = []
        for pr, t in zip(P, idxs):
            d = dec.decode(pr, 5, cfg.lip_temperature); names = [x[0] for x in d["top"]]
            ok1 = names[0] == lex[t]["word"]; top1 += ok1; top5 += lex[t]["word"] in names
            greedy += greedy_ctc_text(pr, dec.blank, vocab) in variants(lex[t]["word"], set(vocab))
            recs.append((d["posterior"], d["gap"], ok1))
        n = len(clips); r = np.array(recs)
        print(f"\n[{pipe}] n={n}  top-1 {top1 / n:.3f}  top-5 {top5 / n:.3f}  greedy exact {greedy / n:.3f}   (chance top-1 ~ {1 / len(lex):.3f})")
        print("  lip_min_post -> coverage / accuracy of accepted words")
        for th in (0.0, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
            m = r[:, 0] >= th
            print(f"   {th:>4.1f}      {m.mean():.2f} / {r[m, 2].mean() if m.any() else float('nan'):.3f}")
        print(f"  median gap (nats): correct {np.median(r[r[:, 2] == 1, 1]) if (r[:, 2] == 1).any() else float('nan'):.1f}  wrong {np.median(r[r[:, 2] == 0, 1]) if (r[:, 2] == 0).any() else float('nan'):.1f}")


if __name__ == "__main__":
    main()
