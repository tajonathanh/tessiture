from datetime import datetime, timezone

import polars as pl
import pytest

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_sessions(track_lists, users=None):
    n = len(track_lists)
    return pl.DataFrame(
        {
            "session_id": [f"s{i}" for i in range(n)],
            "user": users or ["u"] * n,
            "start": [T0] * n,
            "tracks": track_lists,
        }
    )


@pytest.fixture
def small_sessions():
    return make_sessions([["a", "b", "c"], ["a", "b", "d"], ["c", "e", "f"], ["a", "b"]])
