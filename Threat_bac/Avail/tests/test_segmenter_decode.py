"""Logic tests for word segmentation and exhaustive CTC decoding.  Run: python tests/test_segmenter_decode.py"""
import sys, os, json, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import _pkg_alias  # noqa: F401  lets the folder have any name
import numpy as np
from threat_cascade.segmenter import segment_words
from threat_cascade.decode import LexiconCTC

ROOT = os.path.join(os.path.dirname(__file__), "..")
rng = np.random.default_rng(0)


def synth_aperture(words, gaps, T=None, noise=0.004):
    """words: list of lengths (frames); a speaking burst = oscillating aperture."""
    sig, spans, pos = [], [], 0
    for L, g in zip(words, gaps):
        sig += [0.03] * g; pos += g
        t = np.arange(L)
        sig += list(0.03 + 0.22 * np.abs(np.sin(np.pi * t / 6.0)) * np.hanning(L + 2)[1:-1] ** 0.3)
        spans.append((pos, pos + L)); pos += L
    sig += [0.03] * 20
    return np.array(sig) + rng.normal(0, noise, len(sig)), spans


def test_finds_three_words():
    ap, spans = synth_aperture([14, 20, 30], [15, 18, 16])
    segs = segment_words(ap)
    assert len(segs) == 3, segs
    for (s, e), (ts, te) in zip(segs, spans):
        assert abs(s - ts) <= 4 and abs(e - te) <= 5, ((s, e), (ts, te))


def test_silence_gives_nothing():
    assert segment_words(0.03 + rng.normal(0, 0.004, 200)) == []


def test_missing_face_gives_nothing():
    assert segment_words(np.full(100, np.nan)) == []


def test_overlong_run_is_split_to_max_45():
    ap, _ = synth_aperture([95], [15])
    segs = segment_words(ap)
    assert len(segs) >= 2 and all(e - s <= 45 for s, e in segs), segs


def test_short_closure_does_not_split_a_word():
    ap, _ = synth_aperture([30], [15])
    ap[30:33] = 0.03                         # 3-frame lip closure inside the word
    assert len(segment_words(ap)) == 1


def _lex():
    return json.load(open(os.path.join(ROOT, "models", "lexicon.json"), encoding="utf-8")), \
           json.load(open(os.path.join(ROOT, "models", "vocab.json"), encoding="utf-8"))


def test_ctc_matches_keras():
    import keras
    lex, vocab = _lex(); dec = LexiconCTC(lex, vocab, blank=74)
    p = rng.dirichlet(np.ones(75) * 0.15, size=45)
    mine = dec.loglik(p)
    # Keras reference on a handful of single-spelling words
    for wi in rng.choice(len(lex), 6, replace=False):
        v = lex[wi]["variants"][0]; tgt = np.array([[vocab.index(c) for c in v]], np.int32)
        ref = -float(np.asarray(keras.ops.ctc_loss(tgt, np.log(p)[None], np.array([len(v)], np.int32),
                                                    np.array([45], np.int32), mask_index=74))[0])
        if len(lex[wi]["variants"]) == 1:
            assert abs(mine[wi] - ref) < 1e-3, (lex[wi]["word"], mine[wi], ref)


def test_decoder_recovers_planted_word_and_is_fast():
    lex, vocab = _lex(); dec = LexiconCTC(lex, vocab, blank=74)
    hits = 0
    for wi in rng.choice(len(lex), 40, replace=False):
        v = lex[wi]["variants"][0]; ids = [vocab.index(c) for c in v]
        p = np.full((45, 75), 0.02 / 74); p[:, 74] = 0.98
        starts = np.linspace(3, 45 - 3, len(ids)).astype(int)
        for i, s in zip(ids, starts):
            p[s, :] = 0.01 / 74; p[s, i] = 0.7; p[s, 74] = 0.29          # peaky CTC spikes
        p = 0.7 * p + 0.3 * rng.dirichlet(np.ones(75) * 0.3, size=45)    # heavy noise
        p /= p.sum(1, keepdims=True)
        r = dec.decode(p)
        hits += r["top"][0][0] == lex[wi]["word"] or lex[wi]["word"] in [t[0] for t in r["top"]]
    t0 = time.time(); dec.decode(p); ms = (time.time() - t0) * 1e3
    assert hits >= 32, hits
    print(f"   planted-word top-5 recovery {hits}/40 under heavy noise; decode {ms:.0f} ms")
    assert ms < 400


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("PASS", k)
