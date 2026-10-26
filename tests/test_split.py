from datetime import datetime, timedelta, timezone

import polars as pl

from musicrec.data.split import time_split

LATEST = datetime(2026, 3, 1, tzinfo=timezone.utc)


def test_split_by_session_start_days_before_latest():
    ages = {"latest": 0, "d1": 1, "d7": 7, "d8": 8, "d14": 14, "d20": 20}
    df = pl.DataFrame(
        {
            "session_id": list(ages),
            "user": ["u"] * len(ages),
            "start": [LATEST - timedelta(days=d) for d in ages.values()],
            "tracks": [["a"]] * len(ages),
        }
    )
    train, val, test = time_split(df, days=7)
    assert sorted(test["session_id"]) == ["d1", "d7", "latest"]
    assert sorted(val["session_id"]) == ["d14", "d8"]
    assert train["session_id"].to_list() == ["d20"]
