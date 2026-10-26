import zlib

import numpy as np
import polars as pl
from gensim.models import Word2Vec

from musicrec.models.popular import MostPopular


def _stable_hash(s: str) -> int:
    # gensim seeds each vector with hash(); Python's hash() changes per process
    return zlib.crc32(s.encode())


class Item2Vec:
    """Skip-gram word2vec where a session is a sentence and a track is a word."""

    name = "item2vec"

    def __init__(self, vector_size=128, window=10, min_count=1, epochs=10, sample=1e-3, seed=42):
        self.params = dict(vector_size=vector_size, window=window, min_count=min_count,
                           epochs=epochs, sample=sample, seed=seed)

    def fit(self, train: pl.DataFrame) -> None:
        self.popular = MostPopular()
        self.popular.fit(train)
        self.model = Word2Vec(train["tracks"].to_list(), sg=1, workers=1, hashfxn=_stable_hash, **self.params)
        self.wv = self.model.wv

    def knows(self, track: str) -> bool:
        return track in self.wv.key_to_index

    def recommend(self, seeds: list[str], k: int = 500) -> list[str]:
        known = [s for s in seeds if self.knows(s)]
        if not known:
            return self.popular.recommend(seeds, k)
        query = np.mean([self.wv.get_vector(s, norm=True) for s in known], axis=0)
        hits = self.wv.similar_by_vector(query, topn=k + len(seeds))
        exclude = set(seeds)
        recs = [t for t, _ in hits if t not in exclude][:k]
        return self.popular.fill(recs, seeds, k)
