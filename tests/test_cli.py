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


def test_evaluate_with_apple_history(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSICREC_DATA", str(tmp_path / "data"))
    (tmp_path / "data" / "raw").mkdir(parents=True)
    synthetic_dump(tmp_path / "data" / "raw" / "listenbrainz-listens-dump-1-incremental.tar.zst")
    cli.main(["prepare", "--now", str(T_END + DAY)])
    csv = tmp_path / "apple.csv"
    rows = [f"Artist,Song {i},2026-01-01T10:{i:02d}:00.000Z,200000\n" for i in range(8)]
    rows.append("Artist,Not In Catalogue,2026-01-01T10:09:00.000Z,200000\n")
    csv.write_text("Artist Name,Song Name,Event Start Timestamp,Play Duration Milliseconds\n" + "".join(rows))

    out = tmp_path / "results"
    cli.main(["evaluate", "--models", "cooc", "--split", "test", "--apple", str(csv), "--out", str(out)])
    run = next(out.iterdir())
    assert pl.read_csv(run / "metrics.csv")["model"].to_list() == ["cooc", "cooc (apple)"]
    md = (run / "report.md").read_text(encoding="utf-8")
    assert '"in_catalogue_share": 0.8889' in md


def test_human_sheet_and_analyse(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSICREC_DATA", str(tmp_path / "data"))
    (tmp_path / "data" / "raw").mkdir(parents=True)
    synthetic_dump(tmp_path / "data" / "raw" / "listenbrainz-listens-dump-1-incremental.tar.zst")
    cli.main(["prepare", "--now", str(T_END + DAY)])
    csv = tmp_path / "apple.csv"
    rows = [f"Artist,Song {i},2026-01-0{d}T10:{i:02d}:00.000Z,200000\n" for d in (1, 2) for i in range(8)]
    csv.write_text("Artist Name,Song Name,Event Start Timestamp,Play Duration Milliseconds\n" + "".join(rows))

    out = tmp_path / "human"
    cli.main(["human-sheet", "--apple", str(csv), "--model", "cooc", "--n", "2", "--per-source", "1", "--out", str(out)])
    assert (out / "sheet.csv").read_bytes().startswith(b"\xef\xbb\xbf")  # BOM so Excel shows accents
    sheet, key = pl.read_csv(out / "sheet.csv"), pl.read_csv(out / "key.csv")
    assert sorted(key["source"].unique()) == ["model", "popular", "random"]  # cooc never vs itself
    assert sheet.height == 2 * 3 and "source" not in sheet.columns

    sheet.with_columns(pl.lit("save").alias("rating")).write_csv(out / "ratings.csv")
    cli.main(["human-analyse", str(out / "ratings.csv"), "--key", str(out / "key.csv")])
    assert pl.read_csv(out / "analysis.csv")["save_rate"].to_list() == [1.0, 1.0, 1.0]
