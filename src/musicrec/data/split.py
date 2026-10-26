from datetime import timedelta

import polars as pl


def time_split(sessions: pl.DataFrame, days: int = 7) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Test = last `days` before the latest session start (inclusive), val = the `days` before, train = earlier."""
    latest = sessions["start"].max()
    test_from = latest - timedelta(days=days)
    val_from = test_from - timedelta(days=days)
    start = pl.col("start")
    return (
        sessions.filter(start < val_from),
        sessions.filter((start >= val_from) & (start < test_from)),
        sessions.filter(start >= test_from),
    )
