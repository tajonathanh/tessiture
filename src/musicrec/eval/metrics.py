"""Ranking metrics for playlist continuation. All return 0.0 on empty input."""

import math


def r_precision(recs: list[str], hidden: set[str]) -> float:
    if not hidden:
        return 0.0
    return len(set(recs[: len(hidden)]) & hidden) / len(hidden)


def ndcg_at_k(recs: list[str], hidden: set[str], k: int = 10) -> float:
    if not hidden:
        return 0.0
    dcg = sum(1 / math.log2(i + 2) for i, t in enumerate(recs[:k]) if t in hidden)
    idcg = sum(1 / math.log2(i + 2) for i in range(min(k, len(hidden))))
    return dcg / idcg


def recall_at_k(recs: list[str], hidden: set[str], k: int = 50) -> float:
    if not hidden:
        return 0.0
    return len(set(recs[:k]) & hidden) / len(hidden)


def coverage(all_recs: list[list[str]], catalogue_size: int) -> float:
    if catalogue_size == 0:
        return 0.0
    return len({t for recs in all_recs for t in recs}) / catalogue_size


def novelty(recs: list[str], popularity: dict[str, float]) -> float:
    """Mean -log2(share of training sessions containing the track)."""
    if not recs or not popularity:
        return 0.0
    floor = min(popularity.values())
    return sum(-math.log2(popularity.get(t, floor)) for t in recs) / len(recs)


def long_tail_share(recs: list[str], head: set[str]) -> float:
    if not recs:
        return 0.0
    return sum(t not in head for t in recs) / len(recs)
