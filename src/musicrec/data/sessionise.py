"""Turn a stream of listens into listening sessions (pseudo-playlists)."""

from datetime import timedelta

import polars as pl


def sessionise(
    listens: pl.DataFrame, gap_minutes: int = 30, min_len: int = 5, max_len: int = 100
) -> pl.DataFrame:
    """listens: user, listened_at, track -> session_id, user, start, tracks."""
    gap = timedelta(minutes=gap_minutes)
    # track breaks timestamp ties so the order never depends on input row order
    df = listens.sort("user", "listened_at", "track").with_columns(
        new=(pl.col("user") != pl.col("user").shift(1)).fill_null(True)
        | ((pl.col("listened_at") - pl.col("listened_at").shift(1)) > gap).fill_null(True)
    )
    return (
        df.with_columns(sid=pl.col("new").cum_sum())
        .group_by("sid", maintain_order=True)
        .agg(
            pl.col("user").first(),
            pl.col("listened_at").first().alias("start"),
            pl.col("track").unique(maintain_order=True).alias("tracks"),
        )
        .filter(pl.col("tracks").list.len().is_between(min_len, max_len))
        .select(
            (pl.col("user") + ":" + pl.col("start").dt.epoch("s").cast(pl.String)).alias("session_id"),
            "user",
            "start",
            "tracks",
        )
    )


def filter_catalogue(sessions: pl.DataFrame, min_sessions: int = 5, min_len: int = 5) -> pl.DataFrame:
    """Drop tracks seen in fewer than min_sessions sessions, then sessions shorter than min_len."""
    counts = sessions.select(pl.col("tracks").explode()).group_by("tracks").len()
    keep = counts.filter(pl.col("len") >= min_sessions)["tracks"].implode()
    return sessions.with_columns(
        pl.col("tracks").list.filter(pl.element().is_in(keep.first()))
    ).filter(pl.col("tracks").list.len() >= min_len)
