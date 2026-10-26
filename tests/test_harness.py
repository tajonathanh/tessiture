import pytest

from conftest import make_sessions
from musicrec.eval.harness import evaluate, split_session
from musicrec.eval.report import write_report


class Oracle:
    """Recommends exactly what the harness hides (cheats via a lookup)."""

    name = "oracle"

    def __init__(self, answers, known):
        self.answers, self.known = answers, known

    def knows(self, t):
        return t in self.known

    def recommend(self, seeds, k=500):
        return self.answers.get(tuple(seeds), [])[:k]


TRAIN = make_sessions([["a", "b", "c", "d"], ["a", "b", "x", "y"], ["a", "c", "e", "f"]])


def test_split_session_seeds_first_75_percent():
    assert split_session(["1", "2", "3", "4", "5"]) == (["1", "2", "3"], {"4", "5"})
    assert split_session(["1"]) == (["1"], set())


def test_perfect_model_scores_one():
    test = make_sessions([["a", "b", "c", "d"]])
    m = Oracle({("a", "b", "c"): ["d"]}, known={"a", "b", "c", "d"})
    r = evaluate(m, test, TRAIN, "oracle")
    assert r["r_precision"] == 1.0 and r["recall@50"] == 1.0 and r["n_sessions"] == 1


def test_counts_fallback_when_no_seed_is_known():
    test = make_sessions([["p", "q", "r", "s"]])
    r = evaluate(Oracle({}, known=set()), test, TRAIN, "x")
    assert r["n_fallback"] == 1 and r["r_precision"] == 0.0


def test_skips_sessions_with_nothing_to_hide():
    test = make_sessions([["a"], ["a", "b", "c", "d"]])
    r = evaluate(Oracle({}, known={"a"}), test, TRAIN, "x")
    assert r["n_skipped"] == 1 and r["n_sessions"] == 1


def test_mainstream_and_niche_groups():
    # "main" listens to the most popular tracks, "niche" to unseen ones, "mid" in between
    test = make_sessions(
        [["a", "b", "c", "d"], ["d", "e", "f", "x"], ["p", "q", "r", "s"]],
        users=["main", "mid", "niche"],
    )
    answers = {("a", "b", "c"): ["d"], ("d", "e", "f"): ["x"]}  # niche user gets nothing right
    r = evaluate(Oracle(answers, known=set("abcdefxy")), test, TRAIN, "o")
    assert r["r_precision_mainstream"] == 1.0
    assert r["r_precision_niche"] == 0.0


def test_report_files(tmp_path):
    rows = [{"model": "popular", "r_precision": 0.1}, {"model": "cooc", "r_precision": 0.2}]
    write_report(rows, {"dumps": ["d1"]}, tmp_path)
    assert (tmp_path / "metrics.csv").read_text().count("\n") == 3
    md = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "0.224" in md and "cooc" in md and "d1" in md
