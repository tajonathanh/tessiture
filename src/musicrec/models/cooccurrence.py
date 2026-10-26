import numpy as np
import polars as pl
import scipy.sparse as sp

from musicrec.models.base import top_k
from musicrec.models.popular import MostPopular
from musicrec.models.vocab import Vocab


class CoOccurrence:
    """Item-item cosine over sessions, summed across seeds. Scores are computed per query
    (X^T X u) instead of materialising a tracks x tracks matrix."""

    name = "cooc"

    def fit(self, train: pl.DataFrame) -> None:
        vocab = Vocab.from_sessions(train)
        self.popular = MostPopular()
        self.popular.fit_vocab(vocab)
        x = vocab.matrix()
        norms = np.sqrt(self.popular.counts)
        xn = x @ sp.diags(1 / np.maximum(norms, 1e-9))
        self.vocab, self.xn_csc, self.xn_t = vocab, xn.tocsc(), xn.T.tocsr()

    def knows(self, track: str) -> bool:
        return track in self.vocab.index

    def recommend(self, seeds: list[str], k: int = 500) -> list[str]:
        cols = [self.vocab.index[s] for s in seeds if s in self.vocab.index]
        if not cols:
            return self.popular.recommend(seeds, k)
        u = np.asarray(self.xn_csc[:, cols].sum(axis=1)).ravel()
        scores = self.xn_t @ u
        return self.popular.fill(top_k(scores, self.vocab.tracks, set(seeds), k), seeds, k)
