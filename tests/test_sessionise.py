from datetime import datetime, timedelta, timezone

import polars as pl

from musicrec.data.sessionise import filter_catalogue, sessionise

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def listens(rows):
    """rows: (user, minutes after T0, track)"""
    return pl.DataFrame(
        {
            "user": [r[0] for r in rows],
            "listened_at": [T0 + timedelta(minutes=r[1]) for r in rows],
            "track": [r[2] for r in rows],
        }
    )


def test_gap_over_30_minutes_splits():
    df = listens([("u", 0, "a"), ("u", 10, "b"), ("u", 41, "c")])
    s = sessionise(df, min_len=1)
    assert s["tracks"].to_list() == [["a", "b"], ["c"]]


def test_gap_of_exactly_30_minutes_does_not_split():
    df = listens([("u", 0, "a"), ("u", 30, "b")])
    assert sessionise(df, min_len=1)["tracks"].to_list() == [["a", "b"]]


def test_users_never_share_a_session():
    df = listens([("u", 0, "a"), ("v", 1, "b")])
    s = sessionise(df, min_len=1).sort("user")
    assert s["tracks"].to_list() == [["a"], ["b"]]
    assert s["session_id"].to_list() == [f"u:{int(T0.timestamp())}", f"v:{int(T0.timestamp()) + 60}"]


def test_same_timestamp_listens_order_does_not_depend_on_input_order():
    df = listens([("u", 0, t) for t in "abcdefgh"])
    orders = {
        tuple(sessionise(df.sample(fraction=1.0, shuffle=True, seed=i), min_len=1)["tracks"][0])
        for i in range(10)
    }
    assert len(orders) == 1


def test_dedupe_keeps_first_occurrence_order():
    df = listens([("u", i, t) for i, t in enumerate("abac")])
    assert sessionise(df, min_len=1)["tracks"].to_list() == [["a", "b", "c"]]


def test_length_bounds_are_inclusive():
    rows = []
    for user, n in [("n4", 4), ("n5", 5), ("n100", 100), ("n101", 101)]:
        rows += [(user, i, f"{user}-{i}") for i in range(n)]
    s = sessionise(listens(rows))
    assert sorted(s["user"].to_list()) == ["n100", "n5"]


def sessions(track_lists):
    return pl.DataFrame(
        {
            "session_id": [str(i) for i in range(len(track_lists))],
            "user": ["u"] * len(track_lists),
            "start": [T0] * len(track_lists),
            "tracks": track_lists,
        }
    )


def test_filter_catalogue_drops_rare_tracks_then_short_sessions():
    common = ["a", "b", "c", "d"]
    lists = [common + ["x"] for _ in range(4)] + [common + ["y"] for _ in range(1)]
    out = filter_catalogue(sessions(lists), min_sessions=5, min_len=4)
    assert out["tracks"].to_list() == [common] * 5
    out = filter_catalogue(sessions(lists), min_sessions=5, min_len=5)
    assert out.height == 0
