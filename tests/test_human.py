import polars as pl
import pytest

from musicrec.eval.human import analyse, make_sheet


class Fixed:
    def __init__(self, recs):
        self.recs = recs

    def recommend(self, seeds, k=500):
        return [t for t in self.recs if t not in seeds][:k]


CATALOGUE = [f"artist {i}\tsong {i}" for i in range(100)]
SEEDS = [[CATALOGUE[0]], [CATALOGUE[1], CATALOGUE[2]]]
MODELS = {"model": Fixed(CATALOGUE[3:20]), "cooc": Fixed(CATALOGUE[5:25])}  # overlap on purpose


def sheet():
    return make_sheet(SEEDS, MODELS, CATALOGUE, per_source=5, seed=42)


def test_sheet_hides_the_source():
    public, key = sheet()
    assert public.height == 30
    assert "source" not in public.columns
    assert public.columns == ["item_id", "seed_no", "seed", "artist", "title", "youtube_search_url", "rating"]
    assert sorted(key["source"].unique()) == ["cooc", "model", "random"]
    assert key.group_by("source").len().sort("source")["len"].to_list() == [10, 10, 10]


def test_no_repeated_or_seed_tracks_within_a_seed():
    public, _ = sheet()
    for _seed_no, group in public.group_by("seed_no"):
        pairs = list(zip(group["artist"], group["title"]))
        assert len(set(pairs)) == 15
    first = public.filter(pl.col("seed_no") == 0)
    assert ("artist 0", "song 0") not in set(zip(first["artist"], first["title"]))


def test_shuffle_is_deterministic():
    assert sheet()[0].equals(sheet()[0])
    assert sheet()[1]["source"].head(5).n_unique() > 1  # mixed, not grouped by source


def test_analyse_save_rate_with_bootstrap_ci(tmp_path):
    key = pl.DataFrame({"item_id": list(range(20)), "source": ["model"] * 10 + ["random"] * 10})
    ratings = pl.DataFrame({
        "item_id": list(range(20)),
        "rating": ["save"] * 8 + ["skip"] * 2 + ["save"] + ["neutral"] * 9,
    })
    key.write_csv(tmp_path / "key.csv")
    ratings.write_csv(tmp_path / "ratings.csv")
    out = analyse(tmp_path / "ratings.csv", tmp_path / "key.csv", n_boot=2000, seed=42)
    rows = {r["source"]: r for r in out.iter_rows(named=True)}
    assert rows["model"]["save_rate"] == pytest.approx(0.8)
    assert rows["random"]["save_rate"] == pytest.approx(0.1)
    assert rows["model"]["ci_low"] < 0.8 < rows["model"]["ci_high"]


def test_analyse_ignores_blank_ratings_and_reads_excel_semicolon_csv(tmp_path):
    (tmp_path / "key.csv").write_text("item_id,source\n0,model\n1,model\n2,model\n")
    # French Excel: BOM, ';' separator, an unrated row
    (tmp_path / "ratings.csv").write_text(
        "﻿item_id;seed_no;artist;title;rating\n0;0;björk;jóga;save\n1;0;a;b;\n2;0;c;d;skip\n",
        encoding="utf-8",
    )
    row = analyse(tmp_path / "ratings.csv", tmp_path / "key.csv", n_boot=200).row(0, named=True)
    assert row["n"] == 2 and row["n_unrated"] == 1
    assert row["save_rate"] == pytest.approx(0.5)
