"""Exhaustive closed-vocabulary CTC decoding.
Instead of beam search with prefix pruning, score EVERY lexicon word with the exact CTC forward algorithm
(vectorised numpy, ~10 ms for 539 spellings; Keras' ctc_loss needs ~600 ms) and turn the scores into a
posterior over words. That gives (a) the exact best lexicon word, (b) honest top-k, (c) a confidence."""
from __future__ import annotations
import numpy as np

NEG = -1e30


class LexiconCTC:
    def __init__(self, lexicon, vocab, blank):
        sym = {c: i for i, c in enumerate(vocab) if c}
        self.blank, self.words, self.gloss = blank, [], []
        seqs, owner = [], []
        for wi, e in enumerate(lexicon):
            self.words.append(e["word"]); self.gloss.append(e.get("translation", ""))
            for v in e["variants"]:
                seqs.append([sym[c] for c in v]); owner.append(wi)
        self.owner = np.array(owner)
        N, Lmax = len(seqs), max(map(len, seqs))
        S = 2 * Lmax + 1
        self.ext = np.full((N, S), blank, dtype=np.int64)
        self.slen = np.array([2 * len(s) + 1 for s in seqs])
        for n, s in enumerate(seqs):
            self.ext[n, 1:2 * len(s):2] = s
        self.valid = np.arange(S)[None, :] < self.slen[:, None]
        self.skip = np.zeros((N, S), bool)         # s-2 transition allowed: non-blank and different from l'[s-2]
        self.skip[:, 2:] = (self.ext[:, 2:] != blank) & (self.ext[:, 2:] != self.ext[:, :-2])
        self.W = len(self.words)

    def loglik(self, probs):
        """probs (T,C) -> log P(word | clip) summed over all CTC alignments, per word (W,)"""
        lp = np.log(np.clip(np.asarray(probs, np.float64), 1e-30, 1.0))
        lpe = np.where(self.valid[None], lp[:, self.ext], NEG)           # (T,N,S)
        N, S = self.ext.shape
        alpha = np.full((N, S), NEG)
        alpha[:, 0], alpha[:, 1] = lpe[0, :, 0], lpe[0, :, 1]
        for t in range(1, lp.shape[0]):
            a1 = np.concatenate([np.full((N, 1), NEG), alpha[:, :-1]], 1)
            a2 = np.concatenate([np.full((N, 2), NEG), alpha[:, :-2]], 1)
            a2 = np.where(self.skip, a2, NEG)
            alpha = np.logaddexp(np.logaddexp(alpha, a1), a2) + lpe[t]
        rows = np.arange(N)
        ll = np.logaddexp(alpha[rows, self.slen - 1], alpha[rows, self.slen - 2])
        out = np.full(self.W, NEG)
        np.logaddexp.at(out, self.owner, ll)                              # merge alternative spellings
        return out

    def decode(self, probs, top_k=5, temperature=1.0):
        ll = self.loglik(probs)
        z = ll / temperature
        post = np.exp(z - z.max()); post /= post.sum()
        order = np.argsort(-ll)[:top_k]
        path_ll = float(np.log(np.clip(np.asarray(probs, np.float64).max(-1), 1e-30, 1)).sum())    # best single alignment, unconstrained
        return {"top": [(self.words[i], self.gloss[i], float(post[i])) for i in order],
                "posterior": float(post[order[0]]), "ll": float(ll[order[0]]),
                "gap": float(path_ll - ll[order[0]])}
