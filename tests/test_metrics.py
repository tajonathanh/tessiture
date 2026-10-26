import pytest

from musicrec.eval.metrics import (
    coverage,
    long_tail_share,
    ndcg_at_k,
    novelty,
    r_precision,
    recall_at_k,
)

RECS = ["a", "b", "c", "d"]
HIDDEN = {"b", "e"}


def test_r_precision_counts_hits_in_first_len_hidden():
    assert r_precision(RECS, HIDDEN) == 0.5


def test_ndcg_one_hit_at_rank_two():
    assert ndcg_at_k(RECS, HIDDEN, 10) == pytest.approx(0.6309298 / 1.6309298)


def test_recall_at_50():
    assert recall_at_k(RECS, HIDDEN, 50) == 0.5


def test_empty_inputs_score_zero():
    assert ndcg_at_k([], HIDDEN) == 0.0
    assert r_precision(["x"], set()) == 0.0
    assert recall_at_k(["x"], set()) == 0.0


def test_coverage_counts_distinct_recommended_tracks():
    assert coverage([["a", "b"], ["b", "c"]], 10) == 0.3


def test_novelty_is_mean_neg_log2_popularity():
    assert novelty(["a", "b"], {"a": 0.5, "b": 0.25}) == pytest.approx(1.5)


def test_novelty_unknown_track_uses_smallest_popularity():
    assert novelty(["z"], {"a": 0.5, "b": 0.25}) == pytest.approx(2.0)


def test_long_tail_share_excludes_head():
    assert long_tail_share(["a", "b", "c", "d"], head={"a"}) == 0.75
