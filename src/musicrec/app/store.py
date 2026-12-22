"""Event store: SQLAlchemy Core on SQLite (local, tests) or Postgres (Neon). No IP address is ever stored.

All timestamps are naive UTC. `client_ts` is stored as the client sent it, as text (ISO string or epoch), or
null when it does not look like a time."""

import json
import math
import re
import uuid
from datetime import datetime, timedelta, timezone

import polars as pl
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql, sqlite

from musicrec.app.lists import BuiltList

# NUL and lone UTF-16 surrogates (JSON "\ud800" escapes) can't be stored as text by Postgres
BAD_CHARS = re.compile("[\x00\ud800-\udfff]")
# the page sends UUIDs and ISO times; anything looser would let a client put a spreadsheet formula in events.csv
_EVENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_CLIENT_TS = re.compile(r"[0-9][0-9A-Za-z:.+ -]*")
EVENT_TYPES = {"impression", "play", "play_progress", "save", "unsave", "skip", "open_apple", "no_preview"}

md = sa.MetaData()
users = sa.Table(
    "users", md,
    sa.Column("user_id", sa.String, primary_key=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("consent_at", sa.DateTime, nullable=False),
    sa.Column("consent_version", sa.String, nullable=False),
    sa.Column("cohort", sa.String, nullable=False),  # invited | public | thinkaloud
    sa.Column("last_active_at", sa.DateTime, nullable=False),
)
lists = sa.Table(
    "lists", md,
    sa.Column("list_id", sa.String, primary_key=True),
    sa.Column("user_id", sa.String, nullable=False, index=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("phase", sa.String, nullable=False),  # aa | study | post
    sa.Column("path", sa.String, nullable=False),  # model | artist_fallback | popular
    sa.Column("n_seeds_in", sa.Integer, nullable=False),
    sa.Column("n_seeds_matched", sa.Integer, nullable=False),
    sa.Column("seeds", sa.Text, nullable=False),  # JSON
    sa.Column("storefront", sa.String),
)
slots = sa.Table(
    "slots", md,
    sa.Column("list_id", sa.String, primary_key=True),
    sa.Column("position", sa.Integer, primary_key=True),
    sa.Column("track_key", sa.String, nullable=False),
    sa.Column("source", sa.String, nullable=False),
    sa.Column("team", sa.String),  # A | B | null
    sa.Column("team_first", sa.Boolean),
    sa.Column("reason", sa.String),
)
events = sa.Table(
    "events", md,
    sa.Column("event_id", sa.String, primary_key=True),
    sa.Column("list_id", sa.String, nullable=False, index=True),
    sa.Column("position", sa.Integer),
    sa.Column("user_id", sa.String, nullable=False, index=True),
    sa.Column("type", sa.String, nullable=False),
    sa.Column("value", sa.Float),
    sa.Column("client_ts", sa.String),
    sa.Column("server_ts", sa.DateTime, nullable=False),
)
survey = sa.Table(
    "survey", md,
    sa.Column("user_id", sa.String, primary_key=True),
    sa.Column("answers", sa.Text, nullable=False),  # JSON
    sa.Column("created_at", sa.DateTime, nullable=False),
)
TABLES = [users, lists, slots, events, survey]
COHORTS = ("invited", "public", "thinkaloud")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _normalise_url(url: str) -> str:
    # Neon hands out postgres:// or postgresql://; SQLAlchemy needs the psycopg (v3) driver named
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _clean_event(e, own: set, user_id: str, now: datetime) -> dict | None:
    """A storable row, or None if the event is malformed (it is skipped, never fatal to the batch)."""
    if not isinstance(e, dict):
        return None
    eid, typ, lid, pos = e.get("event_id"), e.get("type"), e.get("list_id"), e.get("position")
    if not (isinstance(eid, str) and _EVENT_ID.fullmatch(eid) and isinstance(typ, str) and isinstance(lid, str)):
        return None
    if typ not in EVENT_TYPES or lid not in own:
        return None
    if pos is not None and (isinstance(pos, bool) or not isinstance(pos, int) or not 0 <= pos < 1000):
        return None
    val = e.get("value")
    if val is not None:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return None
        try:
            val = float(val)
        except (OverflowError, ValueError, TypeError):
            return None
        if not math.isfinite(val):
            return None
    ts = e.get("client_ts")
    if ts is not None and not isinstance(ts, (str, int, float)):
        return None
    if isinstance(ts, str) and (len(ts) > 40 or BAD_CHARS.search(ts)):
        return None
    if isinstance(ts, str) and not _CLIENT_TS.fullmatch(ts):
        ts = None  # not a time: keep the event, the report then uses server_ts
    return {"event_id": eid, "list_id": lid, "position": pos, "user_id": user_id, "type": typ, "value": val,
            "client_ts": None if ts is None else str(ts), "server_ts": now}


def _engine_kwargs(url: str) -> dict:
    kw = {"pool_pre_ping": True}
    if url.startswith("postgresql"):
        # Neon's pooled URL is PgBouncer in transaction mode: psycopg's auto-prepared statements break there
        kw["connect_args"] = {"prepare_threshold": None}
    return kw


class Store:
    def __init__(self, url: str):
        url = _normalise_url(url)
        self.engine = sa.create_engine(url, **_engine_kwargs(url))
        self._insert = postgresql.insert if self.engine.dialect.name == "postgresql" else sqlite.insert

    def init_schema(self) -> None:
        md.create_all(self.engine)

    def create_user(self, cohort: str, consent_version: str) -> str:
        if cohort not in COHORTS:
            raise ValueError(f"unknown cohort {cohort!r}")
        uid, now = str(uuid.uuid4()), _now()
        with self.engine.begin() as c:
            c.execute(users.insert().values(user_id=uid, created_at=now, consent_at=now,
                                            consent_version=consent_version, cohort=cohort,
                                            last_active_at=now))
        return uid

    def touch(self, user_id: str) -> None:
        """Stamps activity at most once a day: it only feeds the 12-month purge, and every API call (events
        every 5 s) lands here, so a stamp younger than a day matches no row and nothing is written."""
        now = _now()
        with self.engine.begin() as c:
            c.execute(users.update().where(users.c.user_id == user_id,
                                           users.c.last_active_at < now - timedelta(days=1))
                      .values(last_active_at=now))

    def consent_version_of(self, user_id: str) -> str | None:
        """The notice version this user agreed to, or None if the user doesn't exist."""
        with self.engine.connect() as c:
            return c.execute(sa.select(users.c.consent_version).where(users.c.user_id == user_id)).scalar()

    def reconsent(self, user_id: str, consent_version: str) -> None:
        now = _now()
        with self.engine.begin() as c:
            c.execute(users.update().where(users.c.user_id == user_id)
                      .values(consent_version=consent_version, consent_at=now, last_active_at=now))

    def withdraw(self, user_id: str, marker: str) -> None:
        """Consent withdrawn: the marker never equals a real notice version, so nothing more is logged."""
        with self.engine.begin() as c:
            c.execute(users.update().where(users.c.user_id == user_id).values(consent_version=marker))

    def save_list(self, user_id: str, phase: str, built: BuiltList, seeds_in: int, seeds_matched: int,
                  seeds: list[str], storefront: str) -> str:
        lid = str(uuid.uuid4())
        with self.engine.begin() as c:
            c.execute(lists.insert().values(list_id=lid, user_id=user_id, created_at=_now(), phase=phase,
                                            path=built.path, n_seeds_in=seeds_in, n_seeds_matched=seeds_matched,
                                            seeds=json.dumps(seeds, ensure_ascii=False), storefront=storefront))
            if built.slots:
                c.execute(slots.insert(), [
                    {"list_id": lid, "position": s.position, "track_key": s.track, "source": s.source,
                     "team": s.team, "team_first": s.team_first, "reason": s.reason} for s in built.slots])
        return lid

    def save_events(self, user_id: str, evs: list[dict]) -> int:
        """Insert new events and return how many were new. Events of unknown type, or on a list that does
        not belong to this user, are dropped. Resends (same event_id) are ignored."""
        with self.engine.begin() as c:
            own = {r[0] for r in c.execute(sa.select(lists.c.list_id).where(lists.c.user_id == user_id))}
            now, rows, seen = _now(), [], set()
            for e in evs:
                r = _clean_event(e, own, user_id, now)
                if r is None or r["event_id"] in seen:
                    continue
                seen.add(r["event_id"])
                rows.append(r)
            if not rows:
                return 0
            # one INSERT per row so rowcount is exact on both dialects
            n = 0
            stmt = self._insert(events).on_conflict_do_nothing(index_elements=["event_id"])
            for r in rows:
                n += max(c.execute(stmt, r).rowcount, 0)
            return n

    def save_survey(self, user_id: str, answers: dict) -> None:
        with self.engine.begin() as c:
            c.execute(survey.delete().where(survey.c.user_id == user_id))
            c.execute(survey.insert().values(user_id=user_id, answers=json.dumps(answers, ensure_ascii=False),
                                             created_at=_now()))

    def _delete_users(self, c, ids: list[str]) -> None:
        lids = sa.select(lists.c.list_id).where(lists.c.user_id.in_(ids))
        c.execute(slots.delete().where(slots.c.list_id.in_(lids)))
        c.execute(events.delete().where(sa.or_(events.c.user_id.in_(ids), events.c.list_id.in_(lids))))
        c.execute(lists.delete().where(lists.c.user_id.in_(ids)))
        c.execute(survey.delete().where(survey.c.user_id.in_(ids)))
        c.execute(users.delete().where(users.c.user_id.in_(ids)))

    def delete_user(self, user_id: str) -> None:
        with self.engine.begin() as c:
            self._delete_users(c, [user_id])

    def purge_cohort(self, cohort: str) -> int:
        """Deletes every user of the cohort with all their rows (think-aloud users: data deleted after the
        session). Returns the number of users deleted."""
        with self.engine.begin() as c:
            ids = [r[0] for r in c.execute(sa.select(users.c.user_id).where(users.c.cohort == cohort))]
            if ids:
                self._delete_users(c, ids)
            return len(ids)

    def purge_inactive(self, before: datetime) -> int:
        """Deletes users inactive since before `before` with all their rows, then every orphan row (a list,
        slot, event or survey answer whose user or list no longer exists). Returns the number of users deleted."""
        if before.tzinfo is not None:
            before = before.astimezone(timezone.utc).replace(tzinfo=None)
        with self.engine.begin() as c:
            ids = [r[0] for r in c.execute(sa.select(users.c.user_id).where(users.c.last_active_at < before))]
            if ids:
                self._delete_users(c, ids)
            self._delete_orphans(c)
            return len(ids)

    @staticmethod
    def _delete_orphans(c) -> None:
        uids = sa.select(users.c.user_id)
        c.execute(lists.delete().where(lists.c.user_id.not_in(uids)))
        lids = sa.select(lists.c.list_id)
        c.execute(slots.delete().where(slots.c.list_id.not_in(lids)))
        c.execute(events.delete().where(sa.or_(events.c.user_id.not_in(uids), events.c.list_id.not_in(lids))))
        c.execute(survey.delete().where(survey.c.user_id.not_in(uids)))

    def db_size_bytes(self) -> int | None:
        if self.engine.dialect.name != "postgresql":
            return None
        with self.engine.connect() as c:
            return int(c.execute(sa.text("SELECT pg_database_size(current_database())")).scalar_one())

    def export_tables(self) -> dict[str, pl.DataFrame]:
        out = {}
        with self.engine.connect() as c:
            for t in TABLES:
                rows = [dict(r) for r in c.execute(sa.select(t)).mappings()]
                out[t.name] = (pl.DataFrame(rows, infer_schema_length=None) if rows
                               else pl.DataFrame({col.name: [] for col in t.columns}))
        return out
