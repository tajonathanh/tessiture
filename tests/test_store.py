from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from musicrec import cli
from musicrec.app.lists import BuiltList, Slot
from musicrec.app.store import Store, users


@pytest.fixture
def store(tmp_path):
    s = Store(f"sqlite:///{tmp_path / 's.db'}")
    s.init_schema()
    return s


def built(n=3):
    return BuiltList("model", [Slot(i, f"a\tt{i}", "model", "A" if i % 2 else None, True if i % 2 else None, "why")
                               for i in range(n)])


def mk_list(store, cohort="public"):
    u = store.create_user(cohort, "v1")
    lid = store.save_list(u, "study", built(), 5, 4, ["s1", "s2"], "fr")
    return u, lid


def ev(eid, lid, type="play", pos=0, value=None):
    return {"event_id": eid, "list_id": lid, "position": pos, "type": type, "value": value,
            "client_ts": "2026-10-26T10:00:00Z"}


def test_schema_matches_spec_columns(store):
    t = store.export_tables()
    assert set(t) == {"users", "lists", "slots", "events", "survey"}
    assert set(t["users"].columns) == {"user_id", "created_at", "consent_at", "consent_version", "cohort",
                                       "last_active_at"}
    assert set(t["lists"].columns) == {"list_id", "user_id", "created_at", "phase", "path", "n_seeds_in",
                                       "n_seeds_matched", "seeds", "storefront"}
    assert set(t["slots"].columns) == {"list_id", "position", "track_key", "source", "team", "team_first",
                                       "reason"}
    assert set(t["events"].columns) == {"event_id", "list_id", "position", "user_id", "type", "value",
                                        "client_ts", "server_ts"}
    assert set(t["survey"].columns) == {"user_id", "answers", "created_at"}


def test_list_and_slots_saved(store):
    u, lid = mk_list(store)
    t = store.export_tables()
    assert store.consent_version_of(u) is not None and store.consent_version_of("nope") is None
    assert t["lists"].height == 1 and t["slots"].height == 3
    assert t["lists"]["path"][0] == "model" and t["users"]["cohort"][0] == "public"


def test_events_idempotent_by_event_id(store):
    u, lid = mk_list(store)
    e = ev("e1", lid)
    assert store.save_events(u, [e, e]) == 1
    assert store.save_events(u, [e]) == 0
    row = store.export_tables()["events"].row(0, named=True)
    assert row["user_id"] == u and row["server_ts"] is not None


def test_events_for_other_users_list_ignored(store):
    u, lid = mk_list(store)
    other = store.create_user("public", "v1")
    assert store.save_events(other, [ev("e1", lid)]) == 0
    assert store.export_tables()["events"].height == 0


def test_unknown_event_type_rejected(store):
    u, lid = mk_list(store)
    assert store.save_events(u, [ev("e1", lid, type="hack"), ev("e2", lid, type="play_progress", value=3.5)]) == 1
    assert store.export_tables()["events"]["type"].to_list() == ["play_progress"]


def test_delete_user_removes_all_rows(store):
    u, lid = mk_list(store)
    keep, klid = mk_list(store)
    store.save_events(u, [ev("e1", lid)])
    store.save_events(keep, [ev("e2", klid)])
    store.save_survey(u, {"q": 1})
    store.save_survey(keep, {"q": 2})
    store.delete_user(u)
    t = store.export_tables()
    assert t["users"]["user_id"].to_list() == [keep]
    assert t["lists"].height == 1 and t["slots"].height == 3 and t["events"].height == 1
    assert t["survey"]["user_id"].to_list() == [keep]


def test_no_ip_column_anywhere(store):
    assert not any("ip" in c.lower().split("_") for t in store.export_tables().values() for c in t.columns)


def _age(store, user_id, days):
    with store.engine.begin() as c:
        c.execute(users.update().where(users.c.user_id == user_id).values(
            last_active_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)))


def test_purge_inactive_removes_only_old_users(store):
    old, olid = mk_list(store)
    new, nlid = mk_list(store)
    store.save_events(old, [ev("e1", olid)])
    store.save_survey(old, {"q": 1})
    _age(store, old, 400)
    assert store.purge_inactive(datetime.now(timezone.utc) - timedelta(days=365)) == 1
    t = store.export_tables()
    assert t["users"]["user_id"].to_list() == [new]
    assert t["events"].height == 0 and t["survey"].height == 0 and t["lists"].height == 1


def test_touch_updates_last_active(store):
    u = store.create_user("invited", "v1")
    _age(store, u, 400)
    store.touch(u)
    assert store.purge_inactive(datetime.now(timezone.utc) - timedelta(days=365)) == 0


def test_touch_writes_at_most_once_a_day(store):
    # events arrive every 5 s; last_active_at only feeds the 12-month purge, so a daily stamp is enough
    u = store.create_user("invited", "v1")
    _age(store, u, 0.5)
    before = store.export_tables()["users"]["last_active_at"][0]
    store.touch(u)
    assert store.export_tables()["users"]["last_active_at"][0] == before
    _age(store, u, 2)
    store.touch(u)
    assert store.export_tables()["users"]["last_active_at"][0] > before


def test_db_size_none_on_sqlite(store):
    assert store.db_size_bytes() is None


def test_cli_purge_inactive(tmp_path, capsys):
    url = f"sqlite:///{tmp_path / 'c.db'}"
    s = Store(url)
    s.init_schema()
    old = s.create_user("public", "v1")
    new = s.create_user("public", "v1")
    _age(s, old, 400)
    cli.main(["purge-inactive", "--db", url, "--months", "12"])
    assert "1" in capsys.readouterr().out
    assert s.export_tables()["users"]["user_id"].to_list() == [new]


def test_malformed_events_skipped_not_fatal(store):
    u, lid = mk_list(store)
    bad = [ev("b1", lid, value="abc"), ev("b2", lid, type=["save"]), {**ev("b3", lid), "list_id": {"a": 1}},
           {k: v for k, v in ev("b4", lid).items() if k != "event_id"}, ev("b5", lid, pos="x"),
           ev("b6", lid, value=float("nan")), "junk", ev(["id"], lid),
           ev("b7", lid, value=10**400), ev("b8", lid, pos=10**12), ev("b9", lid, pos=-1)]
    assert store.save_events(u, [ev("ok", lid, value=2.5)] + bad) == 1
    assert store.export_tables()["events"]["event_id"].to_list() == ["ok"]


def test_purge_cohort_removes_all_rows_of_that_cohort(store):
    ta, tlid = mk_list(store, "thinkaloud")
    keep, klid = mk_list(store, "invited")
    store.save_events(ta, [ev("e1", tlid)])
    store.save_events(keep, [ev("e2", klid)])
    store.save_survey(ta, {"q": 1})
    assert store.purge_cohort("thinkaloud") == 1
    t = store.export_tables()
    assert t["users"]["user_id"].to_list() == [keep]
    assert t["lists"]["list_id"].to_list() == [klid] and t["slots"].height == 3
    assert t["events"]["event_id"].to_list() == ["e2"] and t["survey"].height == 0


def test_cli_purge_cohort(tmp_path, capsys):
    url = f"sqlite:///{tmp_path / 'c.db'}"
    s = Store(url)
    s.init_schema()
    s.create_user("thinkaloud", "v1")
    keep = s.create_user("public", "v1")
    cli.main(["purge-cohort", "--db", url, "--cohort", "thinkaloud"])
    assert "purged 1" in capsys.readouterr().out
    assert s.export_tables()["users"]["user_id"].to_list() == [keep]


def test_cli_purge_real_participants_needs_yes(tmp_path):
    url = f"sqlite:///{tmp_path / 'c.db'}"
    s = Store(url)
    s.init_schema()
    s.create_user("public", "v1")
    with pytest.raises(SystemExit, match="--yes"):
        cli.main(["purge-cohort", "--db", url, "--cohort", "public"])
    assert s.export_tables()["users"].height == 1
    cli.main(["purge-cohort", "--db", url, "--cohort", "public", "--yes"])
    assert s.export_tables()["users"].height == 0


def test_cli_fetch_artifacts(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr("musicrec.app.fetch_artifacts.fetch_artifacts",
                        lambda url, dest, sha256: seen.update(url=url, dest=str(dest), sha256=sha256)
                        or {"files": {"a": "x"}})
    cli.main(["fetch-artifacts", "https://x/a.zip", str(tmp_path / "art"), "--sha256", "ab" * 32])
    assert seen == {"url": "https://x/a.zip", "dest": str(tmp_path / "art"), "sha256": "ab" * 32}
    with pytest.raises(SystemExit):  # no pin, no build
        cli.main(["fetch-artifacts", "https://x/a.zip", str(tmp_path / "art")])


def test_purge_inactive_also_removes_orphan_rows(store):
    keep, klid = mk_list(store)
    store.save_events(keep, [ev("e1", klid)])
    gone, glid = mk_list(store)
    store.save_events(gone, [ev("e2", glid)])
    store.save_survey(gone, {"q": 1})
    with store.engine.begin() as c:  # a user row lost without its other rows (e.g. a partial manual delete)
        c.execute(sa.delete(sa.table("users", sa.column("user_id"))).where(sa.column("user_id") == gone))
        c.execute(sa.text("INSERT INTO slots (list_id, position, track_key, source) VALUES ('nolist', 0, 'k', 's')"))
    assert store.purge_inactive(datetime.now(timezone.utc) - timedelta(days=365)) == 0
    t = store.export_tables()
    assert t["users"]["user_id"].to_list() == [keep]
    assert t["lists"]["list_id"].to_list() == [klid] and set(t["slots"]["list_id"].to_list()) == {klid}
    assert t["events"]["event_id"].to_list() == ["e1"] and t["survey"].height == 0


def test_postgres_engine_disables_prepared_statements():
    # Neon's pooled URL goes through PgBouncer in transaction mode, which breaks psycopg's auto-prepare
    from musicrec.app.store import _engine_kwargs
    assert _engine_kwargs("postgresql+psycopg://u:p@h/db")["connect_args"] == {"prepare_threshold": None}
    assert "connect_args" not in _engine_kwargs("sqlite:///x.db")


def test_event_ids_and_text_fields_checked_in_store(store):
    u, lid = mk_list(store)
    bad = [ev("x" * 65, lid), ev("e\x00", lid), ev("e\ud800", lid), {**ev("ts", lid), "client_ts": "t" * 41}]
    assert store.save_events(u, [ev("ok", lid)] + bad) == 1


def test_event_text_can_not_start_a_spreadsheet_formula(store):
    # app-report exports events.csv, which the operator opens in Excel
    u, lid = mk_list(store)
    assert store.save_events(u, [ev('=HYPERLINK("http://x")', lid), ev("+1", lid), ev("a,b", lid)]) == 0
    assert store.save_events(u, [{**ev("ok", lid), "client_ts": "=1+1"}]) == 1  # kept, timed by the server clock
    assert store.export_tables()["events"]["client_ts"].to_list() == [None]
