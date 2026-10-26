import json
import random

import polars as pl

from musicrec import cli
from test_listenbrainz import listen, make_dump

DAY = 86_400
T_END = 1_790_000_000


def synthetic_dump(path):
    """10 users x 30 daily sessions of 6 tracks from a 12-track pool, over the last 30 days."""
    rng = random.Random(1)
    pool = [f"Song {i}" for i in range(12)]
    lines = []
    for u in range(10):
        for d in range(30):
            start = T_END - d * DAY
            lines += [listen(f"u{u}", start + 60 * j, "Artist", t) for j, t in enumerate(rng.sample(pool, 6))]
    lines.append(listen("u0", T_END + 400 * DAY, "Artist", "From the future"))  # bad client clock
    return make_dump(path, lines)


def test_prepare_then_evaluate(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSICREC_DATA", str(tmp_path / "data"))
    (tmp_path / "data" / "raw").mkdir(parents=True)
    synthetic_dump(tmp_path / "data" / "raw" / "listenbrainz-listens-dump-1-incremental.tar.zst")

    cli.main(["prepare", "--now", str(T_END + DAY)])
    processed = tmp_path / "data" / "processed"
    manifest = json.loads((processed / "manifest.json").read_text())
    assert manifest["parse"]["listens"] == 1801
    assert manifest["dropped_future_listens"] == 1
    train, test = pl.read_parquet(processed / "train.parquet"), pl.read_parquet(processed / "test.parquet")
    assert train.height > 0 and test.height > 0
    assert train["start"].max() < test["start"].min()

    out = tmp_path / "results"
    cli.main(["evaluate", "--models", "popular,cooc", "--split", "test", "--out", str(out)])
    run = next(out.iterdir())
    metrics = pl.read_csv(run / "metrics.csv")
    assert metrics["model"].to_list() == ["popular", "cooc"]
    assert (run / "report.md").exists()
