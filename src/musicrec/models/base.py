from typing import Protocol

import numpy as np
import polars as pl


class Recommender(Protocol):
    name: str

    def fit(self, train: pl.DataFrame) -> None: ...

    def recommend(self, seeds: list[str], k: int = 500) -> list[str]: ...

    def knows(self, track: str) -> bool: ...


def top_k(scores: np.ndarray, tracks: list[str], exclude: set[str], k: int) -> list[str]:
    """Tracks with score > 0, best first, ties by track ID (= index order), seeds excluded."""
    idx = np.flatnonzero(scores > 0)
    order = idx[np.lexsort((idx, -scores[idx]))]
    out = []
    for i in order:
        if tracks[i] not in exclude:
            out.append(tracks[i])
            if len(out) == k:
                break
    return out
