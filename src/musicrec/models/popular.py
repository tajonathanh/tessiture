import numpy as np
import polars as pl

from musicrec.models.base import top_k
from musicrec.models.vocab import Vocab


class MostPopular:
    name = "popular"

    def fit(self, train: pl.DataFrame) -> None:
        self.fit_vocab(Vocab.from_sessions(train))

    def fit_vocab(self, vocab: Vocab) -> None:
        self.vocab = vocab
        self.counts = np.asarray(vocab.matrix().sum(axis=0)).ravel()

    def knows(self, track: str) -> bool:
        return track in self.vocab.index

    def recommend(self, seeds: list[str], k: int = 500) -> list[str]:
        return top_k(self.counts, self.vocab.tracks, set(seeds), k)

    def fill(self, recs: list[str], seeds: list[str], k: int) -> list[str]:
        """Pad recs up to k with popular tracks not already used."""
        if len(recs) >= k:
            return recs[:k]
        return recs + self.recommend(list(seeds) + recs, k - len(recs))
