import json
import random
from datetime import datetime, timedelta

import polars as pl

from musicrec.study.report import (
    aa_gate,
    parse_client_ts,
    bot_users,
    cluster_bootstrap,
    decisive_lists,
    final_saves,
    fragility,
    verdict,
    write_app_report,
)

T0 = datetime(2026, 11, 2, 9, 0)
TEAMS = ("cooc", "als")
# 20 slots: random at 5 and 14, the others alternate A/B -> 9 A, 9 B
LAYOUT = "ABABARBABABABARBABAB"
N_BOOT = 2000


class Log:
    """Builds the exact Store.export_tables() schema by hand."""

    def __init__(self):
        self.users, self.lists, self.slots, self.events, self.survey = [], [], [], [], []
        self._n = 0

    def _id(self, prefix):
        self._n += 1
        return f"{prefix}{self._n:06d}"

    def user(self, uid, cohort="public", consent="v1"):
        self.users.append({"user_id": uid, "created_at": T0, "consent_at": T0, "consent_version": consent,
                           "cohort": cohort, "last_active_at": T0})
        return uid

    def event(self, lid, uid, pos, typ, ts, value=None, client_ts=None, event_id=None, server_ts=None):
        """ts is the device clock; client_ts defaults to it as ISO 'Z', server_ts defaults to ts."""
        self.events.append({"event_id": event_id or self._id("e"), "list_id": lid, "position": pos,
                            "user_id": uid, "type": typ, "value": value,
                            "client_ts": client_ts or ts.isoformat() + "Z", "server_ts": server_ts or ts})

    def add_list(self, uid, saves_a=0, saves_b=0, *, phase="study", path="model", at=None, layout=LAYOUT,
                 save_delay=30, teams=TEAMS, seeds=(3, 2), impress=True, progress=None, server_of=None,
                 client_of=None, first="A"):
        """server_of(device_ts, type) -> server_ts and client_of(device_ts, type) -> client_ts string let a
        test move the two clocks apart (default: both equal the device clock). Team slots form rounds of two;
        in each round the slot of team `first` has team_first True."""
        lid = self._id("L")
        at = at or T0
        self.lists.append({"list_id": lid, "user_id": uid, "created_at": at, "phase": phase, "path": path,
                           "n_seeds_in": seeds[0], "n_seeds_matched": seeds[1], "seeds": "[]",
                           "storefront": "fr"})
        todo = {"A": saves_a, "B": saves_b}
        n_team = 0
        for pos, c in enumerate(layout):
            if c == "R":
                source, team = "random", None
            elif path != "model":
                source, team = path, None
            else:
                source, team = teams[0 if c == "A" else 1], c
            team_first = None
            if c in "AB":
                team_first, n_team = c == first, n_team + 1
            self.slots.append({"list_id": lid, "position": pos, "track_key": f"t{pos}", "source": source,
                               "team": team, "team_first": team_first,
                               "reason": None})
            imp = at + timedelta(seconds=pos)
            clocks = lambda ts, typ: {  # noqa: E731
                "server_ts": server_of(ts, typ) if server_of else None,
                "client_ts": client_of(ts, typ) if client_of else None}
            if impress:
                self.event(lid, uid, pos, "impression", imp, **clocks(imp, "impression"))
            if c in todo and todo[c] > 0:
                todo[c] -= 1
                sv = imp + timedelta(seconds=save_delay)
                self.event(lid, uid, pos, "save", sv, **clocks(sv, "save"))
                if progress is not None:
                    self.event(lid, uid, pos, "play_progress", imp + timedelta(seconds=save_delay), progress)
        assert not any(todo.values()), "more saves than slots"
        return lid

    def tables(self):
        schema = {
            "users": {"user_id": pl.String, "created_at": pl.Datetime, "consent_at": pl.Datetime,
                      "consent_version": pl.String, "cohort": pl.String, "last_active_at": pl.Datetime},
            "lists": {"list_id": pl.String, "user_id": pl.String, "created_at": pl.Datetime, "phase": pl.String,
                      "path": pl.String, "n_seeds_in": pl.Int64, "n_seeds_matched": pl.Int64,
                      "seeds": pl.String, "storefront": pl.String},
            "slots": {"list_id": pl.String, "position": pl.Int64, "track_key": pl.String, "source": pl.String,
                      "team": pl.String, "team_first": pl.Boolean, "reason": pl.String},
            "events": {"event_id": pl.String, "list_id": pl.String, "position": pl.Int64, "user_id": pl.String,
                       "type": pl.String, "value": pl.Float64, "client_ts": pl.String,
                       "server_ts": pl.Datetime},
            "survey": {"user_id": pl.String, "answers": pl.String, "created_at": pl.Datetime},
        }
        return {name: pl.DataFrame(getattr(self, name), schema=s) for name, s in schema.items()}


def study_log(n_users, n_lists, p_b, seed=0, phase="study"):
    """Each list is decisive; B wins with probability p_b."""
    rng, log = random.Random(seed), Log()
    for u in range(n_users):
        uid = log.user(f"u{u}")
        for k in range(n_lists):
            b_wins = rng.random() < p_b
            log.add_list(uid, *((1, 2) if b_wins else (2, 1)), phase=phase, at=T0 + timedelta(hours=k))
    return log


def save_events(*rows):
    """rows: (type, server_ts offset s, event_id[, client_ts])"""
    log = Log()
    for r in rows:
        typ, off, eid = r[:3]
        ts = T0 + timedelta(seconds=off)
        log.event("L1", "u1", 3, typ, ts, event_id=eid, client_ts=r[3] if len(r) > 3 else None)
    return log.tables()["events"]


# --- final saved state -------------------------------------------------------------------------

def test_save_unsave_save_counts_once():
    fs = final_saves(save_events(("save", 0, "e1"), ("unsave", 5, "e2"), ("save", 10, "e3"), ("save", 11, "e4")))
    assert fs.select("list_id", "position").rows() == [("L1", 3)]


def test_save_then_unsave_counts_zero():
    assert final_saves(save_events(("save", 0, "e9"), ("unsave", 5, "e1"))).height == 0


def test_same_batch_tie_ordered_by_client_ts():
    # one batch -> same server_ts; event ids are random UUIDs, the client clock gives the real order
    fs = final_saves(save_events(("save", 0, "zz", "2026-11-02T09:00:01.000Z"),
                                 ("unsave", 0, "aa", "2026-11-02T09:00:02.000Z")))
    assert fs.height == 0


# --- primary metric ----------------------------------------------------------------------------

def test_known_winner_detected():
    tables = study_log(30, 10, 0.8).tables()
    d = decisive_lists(tables, "study")
    assert d.height == 300
    assert set(d.columns) >= {"list_id", "user_id", "saves_a", "saves_b", "winner"}
    est, lo, hi = cluster_bootstrap(d, n_boot=N_BOOT)
    assert 0.7 < est < 0.9 and lo > 0.5
    assert verdict(lo, hi, d.height, TEAMS) == "als wins"


def test_null_effect_inconclusive():
    log = Log()
    for u in range(30):
        uid = log.user(f"u{u}")
        n_b = 6 if u % 2 else 4  # half the users lean B, half lean A; overall exactly 0.5
        for k in range(10):
            log.add_list(uid, *((1, 2) if k < n_b else (2, 1)), at=T0 + timedelta(hours=k))
    d = decisive_lists(log.tables(), "study")
    est, lo, hi = cluster_bootstrap(d, n_boot=N_BOOT)
    assert est == 0.5 and lo < 0.5 < hi
    assert verdict(lo, hi, d.height, TEAMS) == "inconclusive at N = 300"


def test_verdict_cooc_wins():
    assert verdict(0.2, 0.45, 120, TEAMS) == "cooc wins"
    assert verdict(0.2, 0.45, 120, "cooc,als") == "cooc wins"


def test_ties_are_not_decisive():
    log = Log()
    uid = log.user("u1")
    log.add_list(uid, 2, 2)
    log.add_list(uid, 0, 0)
    log.add_list(uid, 0, 1)
    d = decisive_lists(log.tables(), "study")
    assert d.rows() and d["winner"].to_list() == ["B"]


def test_random_slot_saves_do_not_count():
    log = Log()
    uid = log.user("u1")
    lid = log.add_list(uid, 0, 0, layout="RRRRRRRRRRRRRRRRRRAB")
    tables = log.tables()
    extra = pl.DataFrame([{"event_id": "x1", "list_id": lid, "position": 0, "user_id": uid, "type": "save",
                           "value": None, "client_ts": None, "server_ts": T0 + timedelta(minutes=5)}],
                         schema=tables["events"].schema)
    tables["events"] = pl.concat([tables["events"], extra])
    assert decisive_lists(tables, "study").height == 0


def test_cluster_ci_wider_than_naive_on_clustered_data():
    log = Log()
    for u in range(20):  # every user always prefers the same side
        uid = log.user(f"u{u}")
        for k in range(10):
            log.add_list(uid, *((1, 2) if u % 2 else (2, 1)), at=T0 + timedelta(hours=k))
    d = decisive_lists(log.tables(), "study")
    _, lo, hi = cluster_bootstrap(d, n_boot=N_BOOT)
    _, nlo, nhi = cluster_bootstrap(d.with_columns(pl.col("list_id").alias("user_id")), n_boot=N_BOOT)
    assert (hi - lo) > 2 * (nhi - nlo)


def test_cluster_bootstrap_is_deterministic():
    d = decisive_lists(study_log(12, 5, 0.6).tables(), "study")
    assert cluster_bootstrap(d, n_boot=500) == cluster_bootstrap(d, n_boot=500)


def test_fallback_lists_excluded():
    log = Log()
    uid = log.user("u1")
    keep = log.add_list(uid, 0, 1)
    fb = log.add_list(uid, 3, 0, path="artist_fallback")
    tables = log.tables()
    # give the fallback list team labels so only the path rule can exclude it
    tables["slots"] = tables["slots"].with_columns(
        pl.when(pl.col("list_id") == fb).then(pl.lit("A")).otherwise(pl.col("team")).alias("team"))
    d = decisive_lists(tables, "study")
    assert d["list_id"].to_list() == [keep]


def test_other_phase_excluded():
    log = Log()
    uid = log.user("u1")
    log.add_list(uid, 0, 1, phase="aa")
    assert decisive_lists(log.tables(), "study").height == 0
    assert decisive_lists(log.tables(), "aa").height == 1


# --- bots --------------------------------------------------------------------------------------

def test_bot_flags():
    log = Log()
    spam, busy, fast, slowish = (log.user(u) for u in ("spam", "busy", "fast", "slowish"))
    for k in range(51):
        log.add_list(spam, at=T0 + timedelta(minutes=k))
    for k in range(50):  # 50 in one day is allowed
        log.add_list(busy, at=T0 + timedelta(minutes=k))
    for k in range(30):  # 60 lists, but over two UTC days
        log.add_list(busy, at=T0 + timedelta(days=1, minutes=k))
    log.add_list(fast, 8, 8, save_delay=5)  # 16 cards saved within 10 s of their impression
    log.add_list(slowish, 8, 7, save_delay=5)  # 15 is allowed
    log.add_list(slowish, 8, 8, save_delay=11)  # too slow to count
    tables = log.tables()
    assert bot_users(tables) == {"spam", "fast"}
    assert set(decisive_lists(tables, "study")["user_id"]) == {"slowish"}


def test_bot_window_uses_client_clock_not_batch_server_ts():
    log = Log()
    one_batch = log.user("one_batch")  # 16 saves 30 s after impression, all flushed in one batch
    log.add_list(one_batch, 8, 8, save_delay=30, server_of=lambda ts, typ: T0 + timedelta(hours=1))
    late_flush = log.user("late_flush")  # 16 saves 5 s after impression, but the saves reached the server late
    log.add_list(late_flush, 8, 8, save_delay=5,
                 server_of=lambda ts, typ: ts + timedelta(minutes=10 if typ == "save" else 0))
    garbled = log.user("garbled")  # unparseable client clock -> server_ts, which is within 10 s
    log.add_list(garbled, 8, 8, save_delay=5, client_of=lambda ts, typ: "not a time")
    assert bot_users(log.tables()) == {"late_flush", "garbled"}


def test_parse_client_ts():
    want = datetime(2026, 11, 2, 9, 0, 0, 500000)
    epoch = (want - datetime(1970, 1, 1)).total_seconds()
    for v in ("2026-11-02T09:00:00.500Z", "2026-11-02T09:00:00.500+00:00", "2026-11-02T11:00:00.500+02:00",
              "2026-11-02T09:00:00.500", str(epoch), str(int(epoch * 1000)), epoch, int(epoch * 1000)):
        assert parse_client_ts(v) == want, v
    for v in (None, "", "not a time", "nan", float("inf"), "1e30", True):
        assert parse_client_ts(v) is None, v


def test_final_save_tie_break_parses_mixed_client_formats():
    # same server_ts; as strings "1793..." < "2026...", but the epoch save is the later event
    later_ms = str(int((datetime(2026, 11, 2, 9, 0, 2) - datetime(1970, 1, 1)).total_seconds() * 1000))
    fs = final_saves(save_events(("save", 0, "a1", later_ms), ("unsave", 0, "a2", "2026-11-02T09:00:01.000Z")))
    assert fs.height == 1


# --- A/A gate ----------------------------------------------------------------------------------

def aa_log(layout=LAYOUT, first=lambda u, k: "AB"[k % 2]):
    log = Log()
    for u in range(20):
        uid = log.user(f"u{u}")
        for k in range(10):
            log.add_list(uid, *((1, 2) if (u + k) % 2 else (2, 1)), phase="aa",
                         at=T0 + timedelta(hours=k), layout=layout, teams=("cooc", "cooc_b"), first=first(u, k))
    return log


def test_aa_gate_passes_on_clean_log():
    gate = aa_gate(aa_log().tables(), n_boot=N_BOOT)
    assert set(gate) == {"slot_balance", "team_first", "impression_balance", "win_rate", "log_completeness"}
    assert all(ok for ok, _ in gate.values()), gate


def test_aa_gate_fails_on_unbalanced_slots():
    skewed = "AAAAARABAAABAARBABAB"  # 13 A / 5 B ~ 72/28
    assert skewed.count("A") == 13 and len(skewed) == 20
    gate = aa_gate(aa_log(skewed).tables(), n_boot=N_BOOT)
    assert gate["slot_balance"][0] is False
    assert gate["log_completeness"][0] is True


def test_aa_gate_fails_when_team_a_always_picks_first():
    gate = aa_gate(aa_log(first=lambda u, k: "A").tables(), n_boot=N_BOOT)
    ok, detail = gate["team_first"]
    assert ok is False and "A 1800 / B 0" in detail
    assert gate["slot_balance"][0] is True  # 9/9 slots per list: this check alone can't see it


def test_aa_gate_fails_on_list_with_19_slots():
    log = aa_log()
    log.add_list(log.user("short"), phase="aa", layout=LAYOUT[:19])
    ok, detail = aa_gate(log.tables(), n_boot=N_BOOT)["log_completeness"]
    assert ok is False and "19" in detail


def test_aa_gate_fails_on_orphan_impression():
    log = aa_log()
    log.event(log.lists[0]["list_id"], "u0", 25, "impression", T0)
    ok, _ = aa_gate(log.tables(), n_boot=N_BOOT)["log_completeness"]
    assert ok is False


def test_aa_gate_fails_on_unbalanced_impressions():
    log = aa_log()
    tables = log.tables()
    b_slots = tables["slots"].filter(pl.col("team") == "B").select("list_id", "position")
    tables["events"] = tables["events"].join(b_slots.with_columns(pl.lit(True).alias("_b")),
                                             on=["list_id", "position"], how="left").filter(
        ~((pl.col("type") == "impression") & pl.col("_b").fill_null(False)
          & (pl.col("list_id").str.slice(-1).cast(pl.Int64) < 6))).drop("_b")
    gate = aa_gate(tables, n_boot=N_BOOT)
    assert gate["impression_balance"][0] is False
    assert gate["slot_balance"][0] is True


def test_aa_gate_handles_empty_log():
    gate = aa_gate(Log().tables(), n_boot=100)
    assert all(ok is False for ok, _ in gate.values())


# --- report ------------------------------------------------------------------------------------

# --- scripted fake users (Sybil attack) --------------------------------------------------------

def null_log():
    """30 honest users, half leaning A and half B; overall exactly 0.5 and nobody one-sided."""
    log = Log()
    for u in range(30):
        uid = log.user(f"u{u}")
        n_b = 6 if u % 2 else 4
        for k in range(10):
            log.add_list(uid, *((1, 2) if k < n_b else (2, 1)), at=T0 + timedelta(hours=k))
    return log


def add_sybils(log, n, team="B", lists=5):
    """A script with a fresh cookie per fake user, one list a day, human-paced saves (30 s), every list won by
    `team`. The model zip is public, so a script can tell which team placed each card."""
    for i in range(n):
        uid = log.user(f"sybil{i}")
        for k in range(lists):
            log.add_list(uid, *((1, 2) if team == "B" else (2, 1)), at=T0 + timedelta(days=k))
    return log


def test_paced_sybils_evade_the_bot_rules_and_flip_the_verdict():
    # Documents the threat the sensitivity check below exists for: the pre-registered bot rules miss it.
    tables = add_sybils(null_log(), 15).tables()
    assert bot_users(tables) == set()
    d = decisive_lists(tables, "study")
    _, lo, hi = cluster_bootstrap(d, n_boot=N_BOOT)
    assert verdict(lo, hi, d.height, TEAMS) == "als wins"


def test_report_warns_when_the_verdict_rests_on_one_sided_users(tmp_path):
    honest = write_app_report(null_log().tables(), tmp_path / "h", "study", TEAMS, n_boot=N_BOOT)
    text = honest.read_text(encoding="utf-8")
    assert "Sensitivity, without one-sided users" in text and "the verdict changes" not in text
    attacked = write_app_report(add_sybils(null_log(), 15).tables(), tmp_path / "s", "study", TEAMS, n_boot=N_BOOT)
    text = attacked.read_text(encoding="utf-8")
    assert "one-sided users (3+ decisive lists, all won by one team): 15" in text
    assert "WARNING: the verdict changes without one-sided users" in text


def test_fragility_counts_the_fake_users_that_change_the_verdict():
    null = decisive_lists(null_log().tables(), "study")
    k = fragility(null, TEAMS, n_boot=N_BOOT)
    assert 1 <= k <= 15  # 15 flipped it above
    strong = decisive_lists(study_log(30, 10, 0.8).tables(), "study")
    assert fragility(strong, TEAMS, n_boot=N_BOOT) > k  # a clear result takes more fakes to overturn


def test_few_clusters_warning_under_10_users(tmp_path):
    report = write_app_report(study_log(5, 10, 0.8).tables(), tmp_path, "study", TEAMS, n_boot=200)
    assert "few clusters: interval may be too narrow" in report.read_text(encoding="utf-8")
    report = write_app_report(study_log(12, 3, 0.8).tables(), tmp_path / "b", "study", TEAMS, n_boot=200)
    assert "few clusters" not in report.read_text(encoding="utf-8")


def test_report_has_week_split_and_cohort_split(tmp_path):
    rng, log = random.Random(3), Log()
    for u in range(12):
        uid = log.user(f"u{u}", cohort="invited" if u < 4 else "public",
                       consent="withdrawn" if u == 0 else "v1")
        for k in range(6):
            b = rng.random() < 0.7
            log.add_list(uid, *((1, 2) if b else (2, 1)), at=T0 + timedelta(days=2 * k + u % 2), progress=12.5)
    log.add_list("u1", path="popular", at=T0 + timedelta(days=1))
    log.survey.append({"user_id": "u2", "answers": json.dumps({"accuracy": 4, "novelty": 2, "comment": "ok"}),
                       "created_at": T0})
    log.survey.append({"user_id": "u3", "answers": json.dumps({"accuracy": 5, "novelty": 3}), "created_at": T0})
    tables = log.tables()

    report = write_app_report(tables, tmp_path, "study", "cooc,als", n_boot=300,
                              db_size_bytes=400 * 1024 ** 2)
    text = report.read_text(encoding="utf-8")
    assert report == tmp_path / "report.md"
    for needle in ("Week 1", "Week 2", "invited", "public", "Verdict", "accuracy", "4.50",
                   "withdrawn", "Cold-start rate", "Seed match rate", "Lists per user", "Playable share",
                   "random", "Neon storage", "70%"):
        assert needle in text, needle
    for name in ("users", "lists", "slots", "events", "survey", "decisive_lists", "source_metrics"):
        assert (tmp_path / f"{name}.csv").exists(), name
    assert "ip" not in [c.lower() for c in pl.read_csv(tmp_path / "users.csv").columns]

    quiet = write_app_report(tables, tmp_path / "q", "study", TEAMS, n_boot=100, db_size_bytes=10 * 1024 ** 2)
    assert "WARNING" not in quiet.read_text(encoding="utf-8").split("## Storage")[1]


def test_cli_app_report(tmp_path):
    from musicrec import cli
    from musicrec.app.lists import BuiltList, Slot
    from musicrec.app.store import Store

    url = f"sqlite:///{(tmp_path / 'app.db').as_posix()}"
    store = Store(url)
    store.init_schema()
    uid = store.create_user("public", "v1")
    slots = [Slot(p, f"t{p}", "random" if c == "R" else TEAMS["AB".index(c)], None if c == "R" else c,
                  None, None) for p, c in enumerate(LAYOUT)]
    lid = store.save_list(uid, "study", BuiltList("model", slots), 3, 2, ["a"], "fr")
    store.save_events(uid, [{"event_id": f"e{p}", "list_id": lid, "position": p, "type": "impression"}
                            for p in range(20)] + [{"event_id": "s1", "list_id": lid, "position": 1,
                                                     "type": "save"}])
    cli.main(["app-report", "--db", url, "--phase", "study", "--teams", "cooc,als",
              "--out", str(tmp_path / "out"), "--n-boot", "100"])
    (run,) = (tmp_path / "out").iterdir()
    text = (run / "report.md").read_text(encoding="utf-8")
    assert "Decisive lists: 1" in text and (run / "events.csv").exists()


def test_report_warns_when_teams_do_not_match_log(tmp_path):
    tables = aa_log().tables()  # logged as cooc vs cooc_b
    text = write_app_report(tables, tmp_path, "aa", TEAMS, n_boot=100).read_text(encoding="utf-8")
    assert "does not match the logged team sources (B=cooc_b)" in text
    text = write_app_report(tables, tmp_path / "ok", "aa", "cooc,cooc_b", n_boot=100).read_text(encoding="utf-8")
    assert "does not match" not in text


# --- exclusions: think-aloud cohort, study window ---------------------------------------------

def test_thinkaloud_users_excluded_from_primary_metric(tmp_path):
    log = study_log(12, 3, 0.8)
    ta = log.user("ta", cohort="thinkaloud")
    for k in range(5):
        log.add_list(ta, 2, 1, at=T0 + timedelta(hours=k))  # cooc wins every think-aloud list
    tables = log.tables()
    d = decisive_lists(tables, "study")
    assert "ta" not in d["user_id"].to_list() and d.height == 36
    text = write_app_report(tables, tmp_path, "study", TEAMS, n_boot=100).read_text(encoding="utf-8")
    assert "Decisive lists: 36" in text and "Think-aloud users excluded" in text


def test_report_window_since_until(tmp_path):
    log = Log()
    uid = log.user("u1")
    early = log.add_list(uid, 1, 2, at=T0 - timedelta(days=1))  # pre-launch test list
    inside = log.add_list(uid, 1, 2, at=T0 + timedelta(hours=1))
    late = log.add_list(uid, 1, 2, at=T0 + timedelta(days=30))
    tables = log.tables()
    text = write_app_report(tables, tmp_path, "study", TEAMS, n_boot=100, since=T0,
                            until=T0 + timedelta(days=21)).read_text(encoding="utf-8")
    assert "Decisive lists: 1" in text
    assert "2026-11-02T09:00Z" in text and "2026-11-23T09:00Z" in text
    dl = pl.read_csv(tmp_path / "decisive_lists.csv")["list_id"].to_list()
    assert dl == [inside] and early not in dl and late not in dl
    # events of out-of-window lists are dropped before anything else
    assert set(pl.read_csv(tmp_path / "events.csv")["list_id"].to_list()) == {inside}
    text = write_app_report(tables, tmp_path / "all", "study", TEAMS, n_boot=100).read_text(encoding="utf-8")
    assert "Decisive lists: 3" in text and "Window: all lists" in text


def test_cli_app_report_window_and_post_phase(tmp_path):
    from musicrec import cli
    from musicrec.app.lists import BuiltList, Slot
    from musicrec.app.store import Store

    url = f"sqlite:///{(tmp_path / 'app.db').as_posix()}"
    store = Store(url)
    store.init_schema()
    uid = store.create_user("public", "v1")
    slots = [Slot(p, f"t{p}", "random" if c == "R" else TEAMS["AB".index(c)], None if c == "R" else c,
                  None, None) for p, c in enumerate(LAYOUT)]
    store.save_list(uid, "post", BuiltList("model", slots), 3, 2, ["a"], "fr")
    cli.main(["app-report", "--db", url, "--phase", "post", "--since", "2000-01-01T00:00Z",
              "--until", "2100-01-01T00:00:00+00:00", "--out", str(tmp_path / "out"), "--n-boot", "50"])
    (run,) = (tmp_path / "out").iterdir()
    text = (run / "report.md").read_text(encoding="utf-8")
    assert "phase `post`" in text and "2000-01-01T00:00Z" in text and "2100-01-01T00:00Z" in text


def _random_cards(rows):
    """rows: (position, impressed, saved, progress) for random slots, plus one model card that must be ignored."""
    data = [{"list_id": f"l{i}", "position": p, "source": "random", "user_id": "u", "impressed": imp,
             "saved": sv, "progress": pr} for i, (p, imp, sv, pr) in enumerate(rows)]
    data.append({"list_id": "lx", "position": 0, "source": "cooc", "user_id": "u", "impressed": True,
                 "saved": True, "progress": 5.0})
    return pl.DataFrame(data, schema={"list_id": pl.String, "position": pl.Int64, "source": pl.String,
                                      "user_id": pl.String, "impressed": pl.Boolean, "saved": pl.Boolean,
                                      "progress": pl.Float64})


def test_position_curve_uses_random_slots_only_and_counts_unseen_cards():
    from musicrec.study.report import position_curve
    curve = position_curve(_random_cards([(0, True, True, None), (0, True, False, 3.0), (0, False, False, None),
                                          (19, True, False, None)]))
    assert curve.height == 20 and curve["cards"].sum() == 4
    p0 = curve.row(0, named=True)
    assert p0["cards"] == 3 and abs(p0["play_or_save_rate"] - 2 / 3) < 1e-9 and abs(p0["seen_rate"] - 2 / 3) < 1e-9
    assert curve.row(19, named=True)["play_or_save_rate"] == 0
    assert curve.row(7, named=True)["cards"] == 0


def test_position_chart_bars_start_at_zero_and_state_the_scale():
    from musicrec.study.report import position_chart, position_curve
    lines = position_chart(position_curve(_random_cards([(0, True, True, None), (1, True, True, None),
                                                         (1, True, False, None)])), width=10)
    text = "\n".join(lines)
    assert " 0 | ██████████ 1.00" in text and " 1 | █████      0.50" in text
    assert "Full bar = 1.00" in text
    assert position_chart(position_curve(_random_cards([]))) == ["(no random slots yet)"]


def test_report_includes_position_bias_section(tmp_path):
    report = write_app_report(study_log(12, 3, 0.8).tables(), tmp_path, "study", TEAMS, n_boot=100)
    text = report.read_text(encoding="utf-8")
    assert "### Position bias (random slots)" in text
    assert (tmp_path / "position_curve.csv").is_file()
