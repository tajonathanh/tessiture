import numpy as np
import polars as pl
import scipy.sparse as sp
from implicit.cpu.als import AlternatingLeastSquares
from threadpoolctl import threadpool_limits

from musicrec.models.popular import MostPopular
from musicrec.models.vocab import Vocab


class ImplicitALS:
    """Implicit-feedback ALS (Hu, Koren & Volinsky 2008) on the sessions x tracks matrix.
    A query session's vector is solved on the fly from its seeds."""

    name = "als"

    def __init__(self, factors=128, regularization=0.01, alpha=40.0, iterations=15, seed=42):
        self.params = dict(factors=factors, regularization=regularization, alpha=alpha,
                           iterations=iterations, random_state=seed)

    def fit(self, train: pl.DataFrame) -> None:
        self.vocab = Vocab.from_sessions(train)
        self.popular = MostPopular()
        self.popular.fit_vocab(self.vocab)
        # one thread keeps results reproducible; implicit warns that BLAS threads slow ALS down
        with threadpool_limits(1, "blas"):
            self.model = AlternatingLeastSquares(**self.params, num_threads=1, calculate_training_loss=False)
            self.model.fit(self.vocab.matrix().tocsr(), show_progress=False)

    def knows(self, track: str) -> bool:
        return track in self.vocab.index

    def recommend(self, seeds: list[str], k: int = 500) -> list[str]:
        cols = sorted({self.vocab.index[s] for s in seeds if s in self.vocab.index})
        if not cols:
            return self.popular.recommend(seeds, k)
        row = sp.csr_matrix((np.ones(len(cols), np.float32), ([0] * len(cols), cols)),
                            shape=(1, len(self.vocab.tracks)))
        ids, _ = self.model.recommend(0, row, N=k, filter_already_liked_items=True, recalculate_user=True)
        exclude = set(seeds)
        recs = [self.vocab.tracks[i] for i in ids if self.vocab.tracks[i] not in exclude]
        return self.popular.fill(recs, seeds, k)
