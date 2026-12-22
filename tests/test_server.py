import json
import random
from datetime import datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from musicrec import cli
from musicrec.app import server
from musicrec.app.importers import MAX_BYTES, MAX_SEEDS
from musicrec.app.lists import BANNER_POPULAR
from musicrec.app.ratelimit import RateLimiter
from musicrec.app.server import Settings, create_app
from musicrec.app.store import Store, users

TRACKS = [f"art{i % 10}\ttitle{i}" for i in range(100)]
SONGS = [{"artist": "art1", "title": "title1"}, {"artist": "art2", "title": "title2"}]


class FakeModels:
    """Fixed rankings, no artefacts. Mirrors the real Models API."""

    def __init__(self):
        self.tracks = TRACKS
        self.artist_top = {a: [t for t in TRACKS if t.startswith(a + "\t")] for a in ("art1", "art2", "art3")}

    def knows(self, track):
        return track in TRACKS

    def knows_artist(self, artist):
        return artist in ("art1", "art2")

    def rank(self, team, seeds, k):
        base = TRACKS[:50] if team == "als" else TRACKS[40:90]
        return [t for t in base if t not in seeds][:k]

    def top_seed(self, seeds, track, team="cooc"):
        return seeds[-1]

    def top_seed_artist(self, known, artist):
        return known[-1]

    def artist_rank(self, artists, k):
        return [a for a in ["art3"] if a not in artists][:k]

    def popular(self, exclude, k):
        return [t for t in reversed(TRACKS) if t not in exclude][:k]


@pytest.fixture
def store(tmp_path):
    return Store(f"sqlite:///{tmp_path / 's.db'}")  # the app must call init_schema itself


def make_settings(**kw):
    base = dict(database_url="unused", artifacts_dir="unused", secure_cookie=False, contact_email="me@example.org",
                operator_name="Op <Name>")
    return Settings(**(base | kw))


def make_client(store, rng_factory=lambda: random.Random(0), **kw):
    app = create_app(make_settings(**kw), models=FakeModels(), store=store, rng_factory=rng_factory)
    return TestClient(app)


@pytest.fixture
def client(store):
    return make_client(store)


def rows(store, table):
    with store.engine.connect() as c:
        return [dict(r) for r in c.execute(sa.text(f"SELECT * FROM {table}")).mappings()]


def recommend(client, songs=SONGS, **extra):
    """The page sends log: true only when the user agreed (localStorage), so that is the default here."""
    return client.post("/api/recommend", json={"songs": songs, "storefront": "fr", "log": True} | extra)


def consent(client, **body):
    r = client.post("/api/consent", json=body)
    assert r.status_code == 200
    return client.cookies.get("uid")


# --- pages ---------------------------------------------------------------------------------

def test_index_and_privacy_pages(store):
    c = make_client(store, contact_email="<a>@x.org")
    assert c.get("/").status_code == 200
    r = c.get("/privacy")
    assert r.status_code == 200
    assert "{{CONTACT_EMAIL}}" not in r.text and "&lt;a&gt;@x.org" in r.text and "<a>@x.org" not in r.text
    assert "{{OPERATOR_NAME}}" not in r.text and r.text.count("Op &lt;Name&gt;") == 2 and "<Name>" not in r.text
    assert c.get("/static/index.html").status_code == 200


# --- consent and cookies ---------------------------------------------------------------------

def test_consent_sets_cookie_and_cohort_from_ref(client, store):
    r = client.post("/api/consent", json={"ref": "friends"})
    assert r.status_code == 200
    sc = r.headers["set-cookie"].lower()
    assert "uid=" in sc and "httponly" in sc and "samesite=lax" in sc and "max-age=34560000" in sc
    assert "secure" not in sc  # secure_cookie=False in tests
    uid = client.cookies.get("uid")
    other = TestClient(client.app)
    other.post("/api/consent", json={})
    cohorts = {r["user_id"]: r["cohort"] for r in rows(store, "users")}
    assert cohorts[uid] == "invited" and cohorts[other.cookies.get("uid")] == "public"
    assert {r["consent_version"] for r in rows(store, "users")} == {"1"}


def test_secure_cookie_flag(store):
    c = make_client(store, secure_cookie=True)
    r = c.post("/api/consent", json={})
    assert "secure" in r.headers["set-cookie"].lower()


def test_consent_twice_keeps_same_user(client, store):
    uid = consent(client)
    assert consent(client) == uid
    assert len(rows(store, "users")) == 1


def test_request_with_cookie_touches_user(client, store):
    uid = consent(client)
    with store.engine.begin() as c:
        c.execute(users.update().values(last_active_at=datetime(2020, 1, 1)))
    recommend(client)
    assert datetime.fromisoformat(str(rows(store, "users")[0]["last_active_at"])) > datetime(2021, 1, 1)
    assert uid


def test_unknown_uid_cookie_is_no_consent_and_cleared(client, store):
    client.post("/api/consent", json={})
    client.cookies.set("uid", "00000000-0000-0000-0000-000000000000")
    r = recommend(client)
    assert r.status_code == 200 and r.json()["list_id"] is None
    assert rows(store, "lists") == []
    assert 'uid=""' in r.headers.get("set-cookie", "") or "max-age=0" in r.headers.get("set-cookie", "").lower()


def test_garbage_uid_cookie_is_no_consent(client, store):
    client.cookies.set("uid", "x" * 5000)
    r = recommend(client)
    assert r.status_code == 200 and r.json()["list_id"] is None


# --- recommend -------------------------------------------------------------------------------

def test_recommend_without_consent_works_and_logs_nothing(client, store):
    r = recommend(client)
    assert r.status_code == 200
    body = r.json()
    assert body["list_id"] is None and body["path"] == "model" and body["banner"] is None
    assert len(body["slots"]) == 20
    assert [s["position"] for s in body["slots"]] == list(range(20))
    for t in ("users", "lists", "slots", "events", "survey"):
        assert rows(store, t) == []


def test_recommend_logged_after_consent_with_phase_and_teams(store):
    c = make_client(store, phase="study", teams=("cooc", "als"))
    uid = consent(c)
    body = recommend(c).json()
    assert body["list_id"]
    (lst,) = rows(store, "lists")
    assert lst["list_id"] == body["list_id"] and lst["user_id"] == uid and lst["phase"] == "study"
    assert lst["storefront"] == "fr" and lst["n_seeds_in"] == 2 and lst["n_seeds_matched"] == 2
    assert json.loads(lst["seeds"]) == ["art1\ttitle1", "art2\ttitle2"]
    slots = rows(store, "slots")
    assert len(slots) == 20
    assert {s["source"] for s in slots} <= {"cooc", "als", "random"}
    assert {s["source"] for s in slots} >= {"cooc", "als"}
    by_pos = {s["position"]: s for s in slots}
    for s in body["slots"]:
        assert by_pos[s["position"]]["track_key"] == f"{s['artist']}\t{s['title']}"


def test_response_never_exposes_team(store):
    c = make_client(store, teams=("cooc", "als"))
    consent(c)
    r = recommend(c)
    for s in r.json()["slots"]:
        assert set(s) == {"position", "artist", "title", "reason"}
    for word in ('"team', '"cooc', '"als"', '"source"', '"random"', '"A"', '"B"'):
        assert word not in r.text


def test_popular_path_has_banner(client):
    body = recommend(client, songs=[{"artist": "nobody", "title": "nothing"}]).json()
    assert body["path"] == "popular" and body["banner"] == BANNER_POPULAR and len(body["slots"]) == 20


def test_recommend_caps_seeds(client):
    songs = [{"artist": f"art{i % 10}", "title": f"title{i % 100}x{i}"} for i in range(MAX_SEEDS + 50)]
    body = recommend(client, songs=songs).json()
    assert body["truncated"] is True


def test_recommend_rejects_non_list(client):
    assert client.post("/api/recommend", json={"songs": "nope"}).status_code == 400
    assert client.post("/api/recommend", content=b"not json",
                       headers={"content-type": "application/json"}).status_code == 400


def test_recommend_skips_malformed_songs_and_strips_nul(client):
    songs = [{"artist": "art1", "title": "title1"}, {"artist": 5}, "x", {"artist": "a\x00b", "title": "c"}]
    r = recommend(client, songs=songs)
    assert r.status_code == 200 and len(r.json()["slots"]) == 20


def test_bad_storefront_not_stored(client, store):
    consent(client)
    recommend(client, storefront="x" * 100)
    assert rows(store, "lists")[0]["storefront"] is None


def post_recommend(app):
    return TestClient(app).post("/api/recommend", json={"songs": SONGS, "storefront": "fr"}).json()


def test_fresh_rng_per_request(store):  # Review Focus 3
    app = create_app(make_settings(), models=FakeModels(), store=store)  # default rng_factory
    lists = {tuple((s["artist"], s["title"]) for s in post_recommend(app)["slots"]) for _ in range(5)}
    assert len(lists) > 1


def test_injected_rng_is_reproducible(store):
    app = create_app(make_settings(), models=FakeModels(), store=store, rng_factory=lambda: random.Random(7))
    assert post_recommend(app) == post_recommend(app)


# --- rate limits -----------------------------------------------------------------------------

def test_rate_limit_returns_429(client):
    for _ in range(20):
        assert recommend(client).status_code == 200
    r = recommend(client)
    assert r.status_code == 429 and "error" in r.json()


def test_rate_limit_keys_by_user_then_forwarded_ip(store):
    c = make_client(store)
    for _ in range(20):
        recommend(c)
    assert recommend(c).status_code == 429
    # another client IP (last X-Forwarded-For hop, the one Render's proxy appends) has its own budget
    r = c.post("/api/recommend", json={"songs": SONGS}, headers={"x-forwarded-for": "10.0.0.1, 203.0.113.9"})
    assert r.status_code == 200
    # a consented user is keyed by user id, not IP
    consent(c)
    assert recommend(c).status_code == 200


def test_spoofed_leading_forwarded_hop_gets_no_fresh_budget(store):
    c = make_client(store)
    for i in range(20):
        h = {"x-forwarded-for": f"198.51.100.{i}, 203.0.113.9"}
        assert c.post("/api/recommend", json={"songs": SONGS}, headers=h).status_code == 200
    h = {"x-forwarded-for": "198.51.100.250, 203.0.113.9"}
    assert c.post("/api/recommend", json={"songs": SONGS}, headers=h).status_code == 429


def test_cloudflare_client_ip_keys_the_budget(store):
    # Live probe 2026-10-27: 62 calls under one key never hit /api/status's 60/min limit, so the last
    # X-Forwarded-For hop changes per request in production. Cloudflare fronts Render and overwrites
    # CF-Connecting-IP, so that header wins whatever the hops say.
    c = make_client(store)
    for i in range(20):
        h = {"cf-connecting-ip": "192.0.2.1", "x-forwarded-for": f"192.0.2.1, 10.0.0.{i}"}
        assert c.post("/api/recommend", json={"songs": SONGS}, headers=h).status_code == 200
    h = {"cf-connecting-ip": "192.0.2.1", "x-forwarded-for": "192.0.2.1, 10.0.0.99"}
    assert c.post("/api/recommend", json={"songs": SONGS}, headers=h).status_code == 429
    h = {"cf-connecting-ip": "192.0.2.2", "x-forwarded-for": "192.0.2.2, 10.0.0.99"}
    assert c.post("/api/recommend", json={"songs": SONGS}, headers=h).status_code == 200


def test_ipv6_clients_are_limited_by_their_64_network(store):
    # one subscriber gets a whole /64: a key per address would hand out a fresh budget for each of them
    c = make_client(store)
    post = lambda ip: c.post("/api/recommend", json={"songs": SONGS}, headers={"cf-connecting-ip": ip}).status_code
    assert [post(f"2001:db8:0:1::{i:x}") for i in range(20)] == [200] * 20
    assert post("2001:db8:0:1:ffff::1") == 429
    assert post("2001:db8:0:2::1") == 200
    # IPv4 written as IPv6 stays one key per IPv4 address
    assert [post("::ffff:192.0.2.1") for _ in range(20)] == [200] * 20
    assert post("192.0.2.1") == 429 and post("::ffff:192.0.2.2") == 200


def test_rate_limiter_sliding_window():
    rl = RateLimiter({"r": 2})
    assert rl.allow("k", "r", 0.0) and rl.allow("k", "r", 1.0)
    assert not rl.allow("k", "r", 59.0)
    assert rl.allow("other", "r", 59.0)
    assert rl.allow("k", "r", 60.5)  # the call at t=0 left the window
    assert not rl.allow("k", "r", 60.6)


def test_rate_limiter_unlimited_route():
    rl = RateLimiter({"r": 1})
    assert all(rl.allow("k", "free", float(i)) for i in range(100))


# --- import ----------------------------------------------------------------------------------

def test_import_text(client):
    r = client.post("/api/import", data={"text": "art1 - title1\nUnknown - Song\nnot a song line"})
    assert r.status_code == 200
    body = r.json()
    assert body["songs"][0] == {"artist": "art1", "title": "title1", "key": "art1\ttitle1"}
    assert body["songs"][1]["key"] is None
    assert body["matched"] == 1 and body["total"] == 2 and body["truncated"] is False
    assert body["skipped"] == {"count": 1, "lines": ["not a song line"]}


def test_import_file(client):
    csv = "Artist,Title\nart2,title2\n".encode()
    r = client.post("/api/import", files={"file": ("p.csv", csv, "text/csv")})
    assert r.status_code == 200 and r.json()["matched"] == 1


def test_import_returns_bad_lines(client):
    r = client.post("/api/import", data={"text": "nothing useful\nstill nothing"})
    assert r.status_code == 400
    body = r.json()
    assert body["error"] and body["format_tried"] == "lines"
    assert body["bad_lines"] == ["nothing useful", "still nothing"]


def test_import_caps_seeds(client):
    text = "\n".join(f"a{i} - t{i}" for i in range(MAX_SEEDS + 10))
    body = client.post("/api/import", data={"text": text}).json()
    assert body["truncated"] is True and len(body["songs"]) == MAX_SEEDS


def test_upload_over_1mb_rejected(client):
    big = b"a - b\n" * (MAX_BYTES // 6 + 1000)
    r = client.post("/api/import", files={"file": ("p.txt", big, "text/plain")})
    assert r.status_code == 413 and "error" in r.json()


def test_import_without_input_is_400(client):
    assert client.post("/api/import", data={}).status_code == 400


def test_non_deezer_url_refused_without_fetching(client, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network called")

    monkeypatch.setattr(server, "fetch_deezer", boom)
    monkeypatch.setattr(server.requests, "get", boom)
    for url in ("http://169.254.169.254/latest", "https://evil.example/deezer.com/playlist/1", "file:///etc/passwd"):
        r = client.post("/api/import", data={"deezer_url": url})
        assert r.status_code == 400 and r.json()["format_tried"] == "deezer"


def test_deezer_url_fetched(client, monkeypatch):
    seen = []

    def fake(pid, http=None):
        seen.append(pid)
        return [("art1", "title1")]

    monkeypatch.setattr(server, "fetch_deezer", fake)
    r = client.post("/api/import", data={"deezer_url": "https://www.deezer.com/fr/playlist/123"})
    assert r.status_code == 200 and seen == [123] and r.json()["matched"] == 1


def test_deezer_network_error_is_502(client, monkeypatch):
    def fail(pid, http=None):
        raise server.requests.ConnectionError("down")

    monkeypatch.setattr(server, "fetch_deezer", fail)
    r = client.post("/api/import", data={"deezer_url": "https://www.deezer.com/playlist/1"})
    assert r.status_code == 502 and "error" in r.json()


def test_import_rate_limited(client):
    for _ in range(10):
        client.post("/api/import", data={"text": "a - b"})
    assert client.post("/api/import", data={"text": "a - b"}).status_code == 429


# --- events ----------------------------------------------------------------------------------

def ev(eid, lid, **kw):
    return {"event_id": eid, "list_id": lid, "position": 0, "type": "play", "client_ts": "2026-10-26T10:00:00Z"} | kw


def test_events_without_cookie_ignored(client, store):
    r = client.post("/api/events", json={"events": [ev("e1", "l1")]})
    assert r.status_code == 204 and rows(store, "events") == []


def test_events_stored_and_malformed_dropped_individually(client, store):
    consent(client)
    lid = recommend(client).json()["list_id"]
    batch = [ev("e1", lid), ev("x" * 65, lid), ev("e3", lid, client_ts="t" * 41), ev("e4\x00", lid),
             ev("e5", lid, type="pl\x00ay"), "nope", ev("e6", lid, position="1"), ev("e7", lid, value=0.5,
                                                                                    type="play_progress")]
    r = client.post("/api/events", json={"events": batch})
    assert r.status_code == 204
    assert sorted(e["event_id"] for e in rows(store, "events")) == ["e1", "e7"]


def test_events_batch_over_200_keeps_first_200(client, store):
    consent(client)
    lid = recommend(client).json()["list_id"]
    r = client.post("/api/events", json={"events": [ev(f"e{i}", lid) for i in range(250)]})
    assert r.status_code == 204 and len(rows(store, "events")) == 200


@pytest.mark.parametrize("body", [b"[]", b"null", b'{"events": 5}', b"garbage", b'{"x": []}'])
def test_events_bad_body_is_204(client, body):
    consent(client)
    r = client.post("/api/events", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 204


# --- delete and survey -----------------------------------------------------------------------

def test_delete_me_clears_everything(client, store):
    uid = consent(client)
    lid = recommend(client).json()["list_id"]
    client.post("/api/events", json={"events": [ev("e1", lid)]})
    assert client.post("/api/survey", json={"answers": {"q1": "yes"}}).status_code == 204
    r = client.delete("/api/me")
    assert r.status_code == 204
    assert "uid=" in r.headers["set-cookie"]
    for t in ("users", "lists", "slots", "events", "survey"):
        assert rows(store, t) == []
    # an old copy of the cookie is now worthless: nothing gets logged
    client.cookies.set("uid", uid)
    assert recommend(client).json()["list_id"] is None
    client.post("/api/events", json={"events": [ev("e2", lid)]})
    assert client.post("/api/survey", json={"answers": {"q": 1}}).status_code == 403
    for t in ("users", "lists", "slots", "events", "survey"):
        assert rows(store, t) == []


def test_survey_requires_consent_and_object(client, store):
    assert client.post("/api/survey", json={"answers": {"q": 1}}).status_code == 403
    consent(client)
    assert client.post("/api/survey", json={"answers": "nope"}).status_code == 400
    assert client.post("/api/survey", json={"answers": {"q": "x" * 20_000}}).status_code == 400
    assert client.post("/api/survey", json={"answers": {"q": 1}}).status_code == 204
    assert json.loads(rows(store, "survey")[0]["answers"]) == {"q": 1}


# --- settings and CLI ------------------------------------------------------------------------

REQUIRED_ENV = {"DATABASE_URL": "sqlite://", "ARTIFACTS_DIR": "/a", "CONTACT_EMAIL": "x@y.z", "OPERATOR_NAME": "J. T."}


def test_settings_from_env(monkeypatch):
    for k, v in (REQUIRED_ENV | {"PHASE": "study", "TEAMS": "cooc, als", "CONSENT_VERSION": "2"}).items():
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert (s.database_url, s.artifacts_dir, s.phase, s.teams, s.consent_version, s.contact_email,
            s.operator_name) == ("sqlite://", "/a", "study", ("cooc", "als"), "2", "x@y.z", "J. T.")
    assert s.secure_cookie is True


def test_settings_defaults(monkeypatch):
    for k in ("PHASE", "TEAMS", "CONSENT_VERSION"):
        monkeypatch.delenv(k, raising=False)
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert s.phase == "aa" and s.teams == ("cooc", "cooc_b") and s.consent_version == "1"


def test_settings_reject_bad_teams(monkeypatch):
    monkeypatch.setenv("TEAMS", "cooc")
    with pytest.raises(ValueError):
        Settings.from_env()


@pytest.mark.parametrize("missing", sorted(set(REQUIRED_ENV) - {"CONTACT_EMAIL"}))  # no email = preview mode
def test_settings_from_env_refuses_empty_required(monkeypatch, missing):
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, "" if k == missing else v)
    with pytest.raises(ValueError, match=missing):
        Settings.from_env()


def test_production_settings_need_operator():
    with pytest.raises(ValueError, match="OPERATOR_NAME"):
        make_settings(secure_cookie=True, operator_name="  ")
    make_settings(secure_cookie=False, operator_name="")  # tests / local http only


def test_no_contact_email_is_preview_mode_not_an_error():
    assert make_settings(secure_cookie=True, contact_email="").study_open is False
    assert make_settings(secure_cookie=True).study_open is True


def test_preview_mode_refuses_consent_and_stores_nothing(store):
    c = make_client(store, contact_email="")
    assert c.get("/api/status").json() == {"consent_version": "1", "consented": False, "study_open": False}
    r = c.post("/api/consent", json={})
    assert r.status_code == 409 and "isn't open yet" in r.json()["error"] and "uid" not in c.cookies
    assert c.post("/api/recommend", json={"songs": SONGS, "log": True}).json()["list_id"] is None
    assert rows(store, "users") == [] and rows(store, "lists") == []
    page = c.get("/privacy").text
    assert "{{CONTACT_EMAIL}}" not in page and "No data is collected until" in page


def test_preview_mode_ignores_an_earlier_consent_but_still_deletes(store):
    uid = make_client(store).post("/api/consent", json={}).cookies["uid"]  # consented while the study was open
    c = make_client(store, contact_email="")
    c.cookies.set("uid", uid)
    assert c.get("/api/status").json()["consented"] is False
    assert c.post("/api/recommend", json={"songs": SONGS, "log": True}).json()["list_id"] is None
    assert rows(store, "lists") == []
    assert c.delete("/api/me").status_code == 204 and rows(store, "users") == []


def test_status_reports_study_open(client):
    assert client.get("/api/status").json()["study_open"] is True


def test_cli_serve(monkeypatch, tmp_path):
    seen = {}
    for k in ("DATABASE_URL", "ARTIFACTS_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CONTACT_EMAIL", "x@y.z")
    monkeypatch.setenv("OPERATOR_NAME", "J. T.")
    monkeypatch.setattr(server, "Models", type("M", (), {"load": staticmethod(lambda d: FakeModels())}))
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app, **kw))
    cli.main(["serve", "--artifacts", str(tmp_path), "--db", f"sqlite:///{tmp_path / 'x.db'}", "--port", "8123"])
    assert seen["port"] == 8123 and seen["access_log"] is False
    assert TestClient(seen["app"]).post("/api/recommend", json={"songs": SONGS}).status_code == 200


def _served(monkeypatch, tmp_path, *args):
    """The app `musicrec serve` starts with no OPERATOR_NAME / CONTACT_EMAIL, as in the README."""
    import uvicorn

    seen = {}
    for k in REQUIRED_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(server, "Models", type("M", (), {"load": staticmethod(lambda d: FakeModels())}))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app, **kw))
    cli.main(["serve", "--artifacts", str(tmp_path), "--db", f"sqlite:///{tmp_path / 'x.db'}", *args])
    return seen["app"]


def test_cli_serve_works_locally_as_the_readme_says(monkeypatch, tmp_path):
    r = TestClient(_served(monkeypatch, tmp_path)).get("/api/status")
    assert r.status_code == 200 and "strict-transport-security" not in r.headers  # plain http


def test_cli_serve_on_a_public_address_keeps_the_production_rules(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="OPERATOR_NAME"):
        _served(monkeypatch, tmp_path, "--host", "0.0.0.0")


# --- cookie lookup only on /api/ ------------------------------------------------------------

class SpyStore(Store):
    def __init__(self, url):
        super().__init__(url)
        self.calls = []

    def consent_version_of(self, user_id):
        self.calls.append("consent_version_of")
        return super().consent_version_of(user_id)

    def touch(self, user_id):
        self.calls.append("touch")
        return super().touch(user_id)


def test_pages_and_static_make_no_store_calls(tmp_path):
    spy = SpyStore(f"sqlite:///{tmp_path / 'spy.db'}")
    c = make_client(spy)
    consent(c)
    spy.calls.clear()
    for path in ("/", "/privacy", "/static/index.html"):
        assert c.get(path).status_code == 200
    assert spy.calls == []
    recommend(c)
    assert spy.calls == ["consent_version_of", "touch"]


def test_stale_cookie_not_cleared_on_pages_but_cleared_on_api(client):
    client.cookies.set("uid", "00000000-0000-0000-0000-000000000000")
    assert "set-cookie" not in client.get("/").headers
    assert "uid=" in recommend(client).headers.get("set-cookie", "")


# --- CSRF / consent forgery ------------------------------------------------------------------

def test_form_and_text_posts_to_consent_refused(client, store):
    r = client.post("/api/consent", data={"ref": "x"})
    assert r.status_code == 403
    r = client.post("/api/consent", content=b"{}", headers={"content-type": "text/plain"})
    assert r.status_code == 403
    r = client.post("/api/consent", content=b"")
    assert r.status_code == 403
    assert rows(store, "users") == [] and "uid" not in client.cookies


@pytest.mark.parametrize("path", ["/api/recommend", "/api/events", "/api/survey"])
def test_non_json_posts_refused(client, path):
    consent(client)
    assert client.post(path, content=b"{}", headers={"content-type": "text/plain"}).status_code == 403


def test_json_with_charset_accepted(client):
    r = client.post("/api/consent", content=b"{}", headers={"content-type": "application/json; charset=utf-8"})
    assert r.status_code == 200


@pytest.mark.parametrize("headers", [{"origin": "https://evil.example"}, {"origin": "null"},
                                     {"sec-fetch-site": "cross-site"}])
def test_cross_site_import_refused(client, headers):
    r = client.post("/api/import", data={"text": "art1 - title1"}, headers=headers)
    assert r.status_code == 403


@pytest.mark.parametrize("headers", [{"origin": "https://evil.example"}, {"sec-fetch-site": "cross-site"}])
def test_cross_site_json_and_delete_refused(client, store, headers):
    assert client.post("/api/consent", json={}, headers=headers).status_code == 403
    assert rows(store, "users") == []
    consent(client)
    assert client.delete("/api/me", headers=headers).status_code == 403
    assert len(rows(store, "users")) == 1


def test_same_origin_requests_work(client):
    same = {"origin": "http://testserver", "sec-fetch-site": "same-origin"}
    assert client.post("/api/consent", json={}, headers=same).status_code == 200
    assert client.post("/api/import", data={"text": "art1 - title1"}, headers=same).status_code == 200
    assert client.post("/api/recommend", json={"songs": SONGS}, headers=same).status_code == 200
    assert client.delete("/api/me", headers=same).status_code == 204


def test_csp_header_on_pages_and_api(client):
    for r in (client.get("/"), client.get("/privacy"), client.get("/static/app.js"), recommend(client)):
        csp = r.headers["content-security-policy"]
        assert "default-src 'self'" in csp and "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
        assert "connect-src 'self' https://itunes.apple.com" in csp
        assert "unsafe-inline" not in csp
        # ASVS v5.0.0-3.4.3; base-uri and form-action do not fall back to default-src
        assert "object-src 'none'" in csp and "base-uri 'none'" in csp and "form-action 'self'" in csp


def test_production_cookie_uses_host_prefix(store):
    # ASVS v5.0.0-3.3.1: __Host- makes the browser refuse the cookie unless Secure, Path=/ and no Domain,
    # so a sibling *.onrender.com app can't plant or overwrite it
    app = create_app(make_settings(secure_cookie=True), models=FakeModels(), store=store)
    c = TestClient(app, base_url="https://testserver")
    r = c.post("/api/consent", json={})
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-uid=") and "Secure" in cookie and "Path=/" in cookie
    assert "domain" not in cookie.lower()
    assert recommend(c).json()["list_id"] is not None  # the prefixed cookie is the one read back
    assert c.delete("/api/me").status_code == 204 and rows(store, "users") == []


def test_hsts_only_in_production(store):
    # ASVS v5.0.0-3.4.1; the live app had none on 2026-10-27
    prod = make_client(store, secure_cookie=True)
    refused = prod.post("/api/decline", json={}, headers={"sec-fetch-site": "cross-site"})
    assert refused.status_code == 403
    for r in (prod.get("/"), prod.get("/api/status"), refused):
        assert r.headers["strict-transport-security"] == "max-age=31536000"
    assert "strict-transport-security" not in make_client(store).get("/").headers  # local http dev


# --- consent version and decline -----------------------------------------------------------------

def test_status_reports_version_and_consent(client):
    r = client.get("/api/status")
    assert r.status_code == 200 and r.json() == {"consent_version": "1", "consented": False, "study_open": True}
    consent(client)
    assert client.get("/api/status").json() == {"consent_version": "1", "consented": True, "study_open": True}


def test_consent_response_carries_version(client):
    assert client.post("/api/consent", json={}).json() == {"consented": True, "consent_version": "1"}


def test_stale_consent_version_is_not_consent(store):
    old = make_client(store, consent_version="1")
    uid = consent(old)
    new = make_client(store, consent_version="2")
    new.cookies.set("uid", uid)
    assert new.get("/api/status").json() == {"consent_version": "2", "consented": False, "study_open": True}
    r = recommend(new)
    assert r.status_code == 200 and r.json()["list_id"] is None
    assert rows(store, "lists") == []
    ev = {"event_id": "e1", "list_id": "l1", "type": "impression", "position": 0}
    assert new.post("/api/events", json={"events": [ev]}).status_code == 204
    assert rows(store, "events") == []
    assert new.post("/api/survey", json={"answers": {"q1": 3}}).status_code == 403
    # agreeing again re-consents the same user to the new version
    r = new.post("/api/consent", json={})
    assert r.status_code == 200 and f"uid={uid}" in r.headers["set-cookie"]
    assert [(u["user_id"], u["consent_version"]) for u in rows(store, "users")] == [(uid, "2")]
    assert new.get("/api/status").json()["consented"] is True
    assert recommend(new).json()["list_id"] is not None


def _tables_empty(store):  # these tests have a single user
    return {t: len(rows(store, t)) for t in ("users", "lists", "slots", "events")} == dict.fromkeys(
        ("users", "lists", "slots", "events"), 0)


def _log_one_event(client, list_id):
    ev = {"event_id": "e-" + list_id, "list_id": list_id, "type": "impression", "position": 0}
    assert client.post("/api/events", json={"events": [ev]}).status_code == 204


def test_decline_withdraws_consent_but_keeps_cookie(client, store):
    uid = consent(client)
    r = client.post("/api/decline", json={})
    assert r.status_code == 200 and r.json() == {"consented": False}
    assert "uid=" not in r.headers.get("set-cookie", "")  # cookie kept so the data can still be deleted
    assert client.cookies.get("uid") == uid
    assert [u["consent_version"] for u in rows(store, "users")] == ["withdrawn"]
    assert client.get("/api/status").json()["consented"] is False
    r = recommend(client)
    assert r.json()["list_id"] is None and rows(store, "lists") == []
    _log_one_event(client, "whatever")
    assert rows(store, "events") == []


def test_delete_after_decline_removes_everything(client, store):
    consent(client)
    _log_one_event(client, recommend(client).json()["list_id"])
    assert len(rows(store, "events")) == 1
    client.post("/api/decline", json={})
    assert client.delete("/api/me").status_code == 204
    assert _tables_empty(store)


def test_delete_with_outdated_consent_version_removes_everything(store):
    old = make_client(store, consent_version="1")
    uid = consent(old)
    _log_one_event(old, recommend(old).json()["list_id"])
    assert len(rows(store, "slots")) > 0
    new = make_client(store, consent_version="2")
    new.cookies.set("uid", uid)
    assert new.delete("/api/me").status_code == 204
    assert _tables_empty(store)


def test_agree_after_decline_reconsents_same_user(client, store):
    uid = consent(client)
    client.post("/api/decline", json={})
    r = client.post("/api/consent", json={})
    assert f"uid={uid}" in r.headers["set-cookie"]
    assert [(u["user_id"], u["consent_version"]) for u in rows(store, "users")] == [(uid, "1")]


def test_decline_without_cookie_is_harmless(client, store):
    assert client.post("/api/decline", json={}).status_code == 200
    assert rows(store, "users") == []


def test_decline_requires_json(client):
    assert client.post("/api/decline", content=b"x", headers={"content-type": "text/plain"}).status_code == 403


def test_privacy_page_shows_consent_version(store):
    r = make_client(store, consent_version="7").get("/privacy")
    assert "{{CONSENT_VERSION}}" not in r.text and "Version 7" in r.text


# --- deploy entry point ------------------------------------------------------------------------

@pytest.fixture
def prod_env(tmp_path, monkeypatch):
    """Environment for app_from_env with fake models (no artefacts on disk)."""
    monkeypatch.setattr(server.Models, "load", staticmethod(lambda path: FakeModels()))
    env = {"DATABASE_URL": f"sqlite:///{(tmp_path / 'env.db').as_posix()}", "ARTIFACTS_DIR": str(tmp_path),
           "CONTACT_EMAIL": "me@example.org", "OPERATOR_NAME": "Jonathan T."}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return env


def test_app_from_env_disables_uvicorn_access_log(prod_env):
    import logging

    access = logging.getLogger("uvicorn.access")
    access.disabled = False
    try:
        server.app_from_env()
        assert access.disabled is True  # client IPs must never reach a log, whatever the start command
    finally:
        access.disabled = False


def test_app_from_env_docstring_has_no_access_log():
    assert "--no-access-log" in server.app_from_env.__doc__


def test_consent_cohort_allowlist(store):
    cohorts = []
    for body in ({"ref": "thinkaloud"}, {"ref": "friends"}, {"ref": " "}, {}):
        c = make_client(store)
        uid = consent(c, **body)
        cohorts.append({r["user_id"]: r["cohort"] for r in rows(store, "users")}[uid])
    assert cohorts == ["thinkaloud", "invited", "public", "public"]


def test_post_phase_accepted(store):
    c = make_client(store, phase="post")
    consent(c)
    recommend(c)
    assert [r["phase"] for r in rows(store, "lists")] == ["post"]


# --- "Use without logging" must hold even if /api/decline never reached the server -------------

@pytest.mark.parametrize("log", [False, None, "true", 1])
def test_consented_cookie_but_log_not_true_stores_nothing(client, store, log):
    consent(client)  # leftover consented cookie; the decline call was lost
    extra = {} if log is None else {"log": log}
    r = client.post("/api/recommend", json={"songs": SONGS, "storefront": "fr"} | extra)
    assert r.status_code == 200 and r.json()["list_id"] is None and len(r.json()["slots"]) == 20
    assert rows(store, "lists") == [] and rows(store, "slots") == []


def test_consented_cookie_and_log_true_stores_list(client, store):
    consent(client)
    r = recommend(client, log=True)
    assert r.json()["list_id"] is not None and len(rows(store, "lists")) == 1


def test_page_sends_log_flag_and_awaits_decline():
    js = (server.STATIC / "app.js").read_text(encoding="utf-8")
    assert 'log: consent() === "agreed"' in js
    assert 'fetch("/api/decline"' not in js  # always through the wake/retry helper
    assert js.count('fetchWake("/api/decline"') == 2


def _old_user(store):
    store.init_schema()
    uid = store.create_user("public", "1")
    with store.engine.begin() as c:
        c.execute(users.update().values(last_active_at=datetime(2020, 1, 1)))
    return uid


def test_startup_purges_inactive_users_when_enabled(store):
    _old_user(store)
    make_client(store)  # purge_on_start defaults to False in Settings (tests)
    assert len(rows(store, "users")) == 1
    make_client(store, purge_on_start=True)
    assert rows(store, "users") == []


def test_purge_on_start_from_env(prod_env, monkeypatch):
    assert Settings.from_env().purge_on_start is True
    monkeypatch.setenv("PURGE_ON_START", "false")
    assert Settings.from_env().purge_on_start is False
    monkeypatch.setenv("PURGE_ON_START", "true")
    old_store = Store(prod_env["DATABASE_URL"])
    _old_user(old_store)
    server.app_from_env()
    assert rows(old_store, "users") == []


# --- lone UTF-16 surrogates are refused like NUL (Postgres can't store them) --------------------

def _post_raw(client, path, obj):
    # json.dumps escapes a lone surrogate as \udXXX, which json.loads turns back into one
    return client.post(path, content=json.dumps(obj).encode(), headers={"content-type": "application/json"})


def test_lone_surrogates_dropped_from_events_songs_and_survey(client, store):
    consent(client)
    lid = recommend(client).json()["list_id"]
    batch = [ev("e1", lid), ev("e2\ud800", lid), ev("e3", lid, client_ts="2026\udfff"), ev("e4", lid, type="pl\udc00")]
    assert _post_raw(client, "/api/events", {"events": batch}).status_code == 204
    assert [e["event_id"] for e in rows(store, "events")] == ["e1"]

    songs = [{"artist": "art1\ud800", "title": "title1"}, {"artist": "art2", "title": "title2"}]
    r = _post_raw(client, "/api/recommend", {"songs": songs, "log": True})
    assert r.status_code == 200
    seeds = json.loads(rows(store, "lists")[-1]["seeds"])
    assert all(not any(0xD800 <= ord(ch) <= 0xDFFF for ch in s) for s in seeds)

    for answers in ({"q": "ok\ud800"}, {"q\udbff": 1}, {"q": ["a", {"b": "\udc00"}]}):
        assert _post_raw(client, "/api/survey", {"answers": answers}).status_code == 400
    assert rows(store, "survey") == []
    assert _post_raw(client, "/api/survey", {"answers": {"q": "fine é"}}).status_code == 204


def test_page_and_static_files_revalidate_after_a_deploy(client):
    for path in ("/", "/static/app.js", "/static/app.css", "/static/index.html"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers.get("cache-control") == "no-cache", path


def test_fonts_are_cached_for_good(client):
    r = client.get("/static/fonts/nunito-sans-latin-wght.woff2")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    assert "immutable" not in client.get("/static/fonts/missing.woff2").headers.get("cache-control", "")


@pytest.mark.parametrize("data", [b"\xff\xfea", b"artist\ttitle\n" + b"a" * 200_000 + b"\tx"])
def test_unreadable_files_are_a_400_not_a_500(client, data):
    assert client.post("/api/import", files={"file": ("p.txt", data, "text/plain")}).status_code == 400


def test_absurd_deezer_link_is_a_400_not_a_500(client):
    url = "https://www.deezer.com/playlist/" + "9" * 5000
    assert client.post("/api/import", data={"deezer_url": url}).status_code == 400
