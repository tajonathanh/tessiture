"""Read 'Apple Music Play Activity.csv' from the privacy.apple.com export."""

from pathlib import Path

import polars as pl

from musicrec.data.listenbrainz import track_key
from musicrec.data.sessionise import sessionise

# Column names reported by public guides; checked when the real export arrives.
ARTIST, TITLE, START, DURATION = "Artist Name", "Song Name", "Event Start Timestamp", "Play Duration Milliseconds"
MIN_PLAY_MS = 30_000  # shorter plays are skips, not listens


def read_play_activity(csv: Path) -> pl.DataFrame:
    """-> user ('me'), listened_at UTC, track."""
    df = pl.read_csv(csv, infer_schema=False)
    missing = [c for c in (ARTIST, TITLE, START) if c not in df.columns]
    if missing:
        raise ValueError(f"missing columns {missing}; file has {df.columns}")
    if DURATION in df.columns:
        df = df.filter(pl.col(DURATION).cast(pl.Int64, strict=False).fill_null(0) >= MIN_PLAY_MS)
    df = df.select(
        pl.lit("me").alias("user"),
        pl.col(START).str.to_datetime(time_zone="UTC", strict=False).alias("listened_at"),
        pl.struct(ARTIST, TITLE)
        .map_elements(lambda r: track_key(r[ARTIST], r[TITLE]), return_dtype=pl.String)
        .alias("track"),
    )
    return df.drop_nulls()


def apple_sessions(csv: Path) -> tuple[pl.DataFrame, dict[str, int]]:
    rows = pl.read_csv(csv, infer_schema=False).height
    plays = read_play_activity(csv)
    sessions = sessionise(plays)
    return sessions, {"rows": rows, "plays": plays.height, "sessions": sessions.height}
