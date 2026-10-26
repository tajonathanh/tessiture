import pytest

from musicrec.models.cooccurrence import CoOccurrence
from musicrec.models.popular import MostPopular
from musicrec.models.vocab import Vocab


def fitted(cls, sessions):
    m = cls()
    m.fit(sessions)
    return m


def test_vocab_matrix_is_binary_sessions_by_tracks(small_sessions):
    v = Vocab.from_sessions(small_sessions)
    assert v.tracks == ["a", "b", "c", "d", "e", "f"]
    x = v.matrix()
    assert x.shape == (4, 6)
    assert x[0, v.index["c"]] == 1 and x[3, v.index["c"]] == 0


def test_most_popular_orders_by_count_then_id(small_sessions):
    assert fitted(MostPopular, small_sessions).recommend(["a"])[:2] == ["b", "c"]
    assert fitted(MostPopular, small_sessions).recommend([], k=6) == ["a", "b", "c", "d", "e", "f"]


def test_cooccurrence_ranks_co_listened_tracks_first(small_sessions):
    recs = fitted(CoOccurrence, small_sessions).recommend(["a"])
    assert recs[0] == "b"
    assert recs.index("d") < recs.index("e")


def test_cooccurrence_unknown_seeds_fall_back_to_popularity(small_sessions):
    m = fitted(CoOccurrence, small_sessions)
    assert not m.knows("zzz")
    assert m.recommend(["zzz"], k=2) == ["a", "b"]


@pytest.mark.parametrize("cls", [MostPopular, CoOccurrence])
def test_never_returns_seeds_and_respects_k(cls, small_sessions):
    m = fitted(cls, small_sessions)
    recs = m.recommend(["a", "c"], k=3)
    assert len(recs) <= 3 and not {"a", "c"} & set(recs)


@pytest.mark.parametrize("cls", [MostPopular, CoOccurrence])
def test_deterministic(cls, small_sessions):
    assert fitted(cls, small_sessions).recommend(["c"]) == fitted(cls, small_sessions).recommend(["c"])
