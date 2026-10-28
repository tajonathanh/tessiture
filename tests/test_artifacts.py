import json
import math
import random
import subprocess
import sys

import numpy as np
import polars as pl
import pytest

from conftest import make_sessions
from musicrec.app.artifacts import Models, export_artifacts
from musicrec.app.matching import rekey
from musicrec.models.als import ImplicitALS
from musicrec.models.cooccurrence import CoOccurrence

# 12 artists in 3 "scenes" of 4; each artist has 5 titles. Artist "a" has title "b", so "a\tb" exists.
SCENES = ["abcd", "efgh", "ijkl"]
TITLES = "bcdef"
# v1-style keys that the v2 rekey merges ("a\tb", "a\tc") or drops (None)
QUIRKS = ["A\tB (Live", "a & z\tc", "q\t("]


def rekeyed(sessions: pl.DataFrame) -> pl.DataFrame:
    def fix(tracks):
        out = []
        for t in tracks:
            k = rekey(t)
            if k is not None and k not in out:
                out.append(k)
        return out

    return sessions.with_columns(pl.Series("tracks", [fix(t) for t in sessions["tracks"]]))


@pytest.fixture
def sessions():
    rng = random.Random(0)
    scenes = [[f"{a}\t{t}" for a in s for t in TITLES] for s in SCENES]
    everything = [t for s in scenes for t in s]
    lists = []
    for i in range(400):
        tracks = rng.sample(scenes[i % 3], rng.randint(4, 10))
        if rng.random() < 0.2:
            tracks.append(rng.choice(everything))
        if rng.random() < 0.15:
            tracks += QUIRKS
        lists.append(tracks)
    return make_sessions(lists)


@pytest.fixture
def exported(tmp_path, sessions):
    manifest = export_artifacts(sessions, tmp_path, als_factors=8, als_alpha=10)
    return tmp_path, manifest


def test_cooc_rank_matches_v1(exported, sessions):
    path, _ = exported
    m, v1 = Models.load(path), CoOccurrence()
    v1.fit(rekeyed(sessions))
    for seeds in (["a\tb"], ["a\tb", "e\tc", "i\tf"], ["c\td", "q\tnope"]):
        assert m.rank("cooc", seeds, 5) == v1.recommend(seeds, 5)
        assert m.rank("cooc_b", seeds, 5) == m.rank("cooc", seeds, 5)


def test_als_numpy_solve_matches_implicit_top10(exported, sessions):
    # implicit 0.7.3 recalculate_user: c = alpha * r on observed items,
    # u = (YtY + reg*I + Yt(C-I)Y)^-1 Yt C p
    path, _ = exported
    m = Models.load(path)
    v1_als = ImplicitALS(factors=8, alpha=10, regularization=0.01)
    v1_als.fit(rekeyed(sessions))
    for seeds in (["a\tb", "b\tc", "c\td"], ["e\tb", "f\tf"], ["i\tc", "a\tb", "l\te"]):
        ours = m.rank("als", seeds, 10)
        assert len(ours) == 10 and not set(ours) & set(seeds)
        assert set(ours) == set(v1_als.recommend(seeds, 10))


def test_top_seed_is_largest_contributor(exported, sessions):
    path, _ = exported
    m = Models.load(path)
    sets: dict[str, set[int]] = {}
    for row, tracks in enumerate(rekeyed(sessions)["tracks"]):
        for t in tracks:
            sets.setdefault(t, set()).add(row)

    def cos(a, b):
        return len(sets[a] & sets[b]) / math.sqrt(len(sets[a]) * len(sets[b]))

    seeds = ["a\tb", "e\tc", "i\tf"]
    for track in ["b\td", "f\te", "k\tb", "a\tc"]:
        assert m.top_seed(seeds, track) == max(seeds, key=lambda s: cos(s, track))
    assert m.top_seed(["q\tnope", "e\tc"], "f\te") == "e\tc"


def test_artist_rank_prefers_co_listened_artists(exported):
    path, _ = exported
    m = Models.load(path)
    assert m.knows_artist("a") and not m.knows_artist("q") and not m.knows_artist("z")
    assert set(m.artist_rank(["a"], 3)) == {"b", "c", "d"}
    assert set(m.artist_rank(["e", "nobody"], 3)) == {"f", "g", "h"}
    assert m.artist_rank(["nobody"], 3) == []


def test_vocab_popular_and_artist_top(exported, sessions):
    path, manifest = exported
    m = Models.load(path)
    assert m.tracks == sorted({t for ts in rekeyed(sessions)["tracks"] for t in ts})
    assert m.knows("a\tb") and not m.knows("A\tB (Live") and not m.knows("q\t(")
    pop = m.popular(set(), 3)
    assert len(pop) == 3 and "a\tb" not in m.popular({"a\tb"}, 60)
    top = json.loads((path / "artist_top.json").read_text(encoding="utf-8"))
    assert set(top) == set("abcdefghijkl") and all(len(v) == 5 for v in top.values())
    assert set(top["a"][:2]) == {"a\tb", "a\tc"}  # boosted by the merged quirk keys
    assert set(manifest["files"]) == {
        "vocab.json", "cooc_xn.npz", "popularity.npy", "als_items.npy", "als_meta.json",
        "artist_vocab.json", "artist_xn.npz", "artist_top.json"}
    assert json.loads((path / "manifest.json").read_text(encoding="utf-8")) == manifest


def test_unknown_seeds_rank_empty(exported):
    m = Models.load(exported[0])
    assert m.rank("cooc", ["q\tnope"], 5) == [] and m.rank("als", [], 5) == []
    with pytest.raises(ValueError):
        m.rank("item2vec", ["a\tb"], 5)


def test_missing_file_named(tmp_path):
    with pytest.raises(FileNotFoundError, match="als_items.npy"):
        Models.load(tmp_path)


def test_serving_does_not_import_implicit():
    code = "import musicrec.app.artifacts, sys; assert 'implicit' not in sys.modules and 'gensim' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_export_models_command(tmp_path, monkeypatch, sessions, capsys):
    from musicrec.cli import main

    monkeypatch.setenv("MUSICREC_DATA", str(tmp_path))
    (tmp_path / "processed").mkdir()
    sessions.write_parquet(tmp_path / "processed" / "train.parquet")
    main(["export-models", "--out", str(tmp_path / "art"), "--als-factors", "8", "--als-alpha", "10"])
    printed = capsys.readouterr().out
    assert '"als_items.npy"' in printed and "MB on disk" in printed and "tracemalloc peak" in printed
    assert Models.load(tmp_path / "art").knows("a\tb")


def test_als_top_seed_is_largest_term_of_the_score(exported):
    # the ALS score is linear in the seeds: y_i . u with u = A^-1 (alpha * sum y_s), so seed s contributes
    # alpha * y_i . A^-1 y_s and the terms add up to the full score
    path, _ = exported
    m = Models.load(path)
    seeds = ["a\tb", "e\tc", "i\tf"]
    cols = sorted(m._index[s] for s in seeds)
    ys = m._y[cols].astype(np.float32)
    a = m._yty + m._reg * np.eye(len(m._yty), dtype=np.float32) + (m._alpha - 1) * (ys.T @ ys)
    u = np.linalg.solve(a, m._alpha * ys.sum(axis=0))
    for track in ["b\td", "f\te", "k\tb", "a\tc"]:
        y = m._y[m._index[track]].astype(np.float32)
        terms = {s: float(m._alpha * y @ np.linalg.solve(a, m._y[m._index[s]].astype(np.float32))) for s in seeds}
        assert math.isclose(sum(terms.values()), float(y @ u), rel_tol=1e-3, abs_tol=1e-5)
        assert m.top_seed(seeds, track, "als") == max(seeds, key=terms.get)
    assert m.top_seed(["q\tnope", "e\tc"], "f\te", "als") == "e\tc"


def test_top_seed_artist_is_most_co_listened(exported):
    path, _ = exported
    m = Models.load(path)
    known = [a for a in m.artists[:3]]
    target = m.artists[3]
    cos = (m._xa[:, [m._a_index[a] for a in known]].T @ m._xa[:, [m._a_index[target]]]).toarray().ravel()
    assert m.top_seed_artist(known, target) == known[int(np.argmax(cos))]
    assert m.top_seed_artist(["nobody", known[1]], "nobody either") == "nobody"
