"""The public web app: consent, playlist import, recommendations and study logging.

Privacy rules enforced here: nothing is stored without a valid consent cookie (`uid`, a user that still exists
and agreed to the current notice version);
client IPs are only used in memory as rate-limit keys and never logged or stored; responses never reveal which
team picked a track."""

import html
import json
import logging
import os
import random
import re
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.datastructures import UploadFile

from musicrec.app.artifacts import Models
from musicrec.app.importers import (MAX_BYTES, MAX_SEEDS, ImportFormatError, deezer_playlist_id, fetch_deezer,
                                    parse_playlist_detailed)
from musicrec.app.lists import BANNER_POPULAR, build_list
from musicrec.app.matching import Matcher, artist_of, track_key_v2
from musicrec.app.ratelimit import RateLimiter
from musicrec.app.store import Store

STATIC = Path(__file__).parent / "static"
COOKIE = "uid"  # local http dev; production (https) uses HOST_COOKIE
HOST_COOKIE = "__Host-uid"  # ASVS 3.3.1: Secure, Path=/, no Domain, or the browser drops it
COOKIE_MAX_AGE = 400 * 24 * 3600
LIMITS = {"import": 10, "recommend": 20, "events": 120, "consent": 10, "survey": 10, "status": 60}
TEAMS = {"cooc", "cooc_b", "als"}
PHASES = {"aa", "study", "post"}  # post: after the study, the winner keeps being interleaved
THINKALOUD = "thinkaloud"  # ?ref=thinkaloud: pre-registered exclusion, deleted with `musicrec purge-cohort`
UPLOAD_CAP = MAX_BYTES + 64_000  # the file itself may be MAX_BYTES; leave room for multipart framing
JSON_CAP = 256_000
SURVEY_CAP = 16_000
MAX_FIELD = 300  # chars kept of an artist or title
MAX_EVENTS = 200
RETENTION_DAYS = 365  # privacy notice: data of users inactive for 12 months is deleted automatically
WITHDRAWN = "withdrawn"  # consent_version of a user who chose "Use without logging"; never a real version
TOO_MANY = "Too many requests. Please wait a minute and try again."
# The page talks to iTunes directly (search API, artwork on mzstatic, previews on apple.com hosts); nothing inline.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' https://*.mzstatic.com data:; "
       "media-src https://*.apple.com https://*.itunes.apple.com; connect-src 'self' https://itunes.apple.com; "
       "frame-ancestors 'none'")
# NUL and lone UTF-16 surrogates (JSON "\ud800" escapes) can't be stored as text by Postgres
_BAD_CHARS = re.compile("[\x00\ud800-\udfff]")
_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
            "Content-Security-Policy": CSP}


@dataclass
class Settings:
    database_url: str
    artifacts_dir: str
    phase: str = "aa"
    teams: tuple[str, str] = ("cooc", "cooc_b")
    consent_version: str = "1"
    contact_email: str = ""
    operator_name: str = ""
    secure_cookie: bool = True  # True = production (https)
    purge_on_start: bool = False  # from_env turns it on: delete users inactive for 12 months at every start

    def __post_init__(self):
        self.teams = tuple(self.teams)
        if self.consent_version == WITHDRAWN:
            raise ValueError(f"consent_version {WITHDRAWN!r} is reserved")
        if len(self.teams) != 2 or not set(self.teams) <= TEAMS:
            raise ValueError(f"teams must be two of {sorted(TEAMS)}, got {self.teams!r}")
        if self.phase not in PHASES:
            raise ValueError(f"phase must be one of {sorted(PHASES)}, got {self.phase!r}")
        if self.secure_cookie and not self.operator_name.strip():  # production: the notice must name who runs it
            raise ValueError("OPERATOR_NAME is empty: the privacy notice needs it in production")

    @property
    def study_open(self) -> bool:
        """No contact address yet = preview mode: the app works but nobody can consent and nothing is logged."""
        return bool(self.contact_email.strip())

    @classmethod
    def from_env(cls, **overrides) -> "Settings":
        """Settings from the environment; overrides that are not None win (e.g. `musicrec serve --db`)."""
        e = os.environ
        kw = dict(
            database_url=e.get("DATABASE_URL", ""),
            artifacts_dir=e.get("ARTIFACTS_DIR", ""),
            phase=e.get("PHASE", "aa"),
            teams=tuple(t.strip() for t in e.get("TEAMS", "cooc,cooc_b").split(",")),
            consent_version=e.get("CONSENT_VERSION", "1"),
            contact_email=e.get("CONTACT_EMAIL", ""),
            operator_name=e.get("OPERATOR_NAME", ""),
            purge_on_start=e.get("PURGE_ON_START", "true").strip().lower() not in ("0", "false", "no", "off"),
        ) | {k: v for k, v in overrides.items() if v is not None}
        for name in ("database_url", "artifacts_dir"):
            if not str(kw[name]).strip():
                raise ValueError(f"{name.upper()} is empty: set it in the environment")
        return cls(**kw)


class _Event(BaseModel):
    """One logged event. Anything that fails here is dropped on its own; the rest of the batch is kept."""
    model_config = ConfigDict(strict=True, extra="ignore")
    event_id: str = Field(min_length=1, max_length=64)
    list_id: str = Field(min_length=1, max_length=64)
    type: str = Field(min_length=1, max_length=32)
    position: int | None = None
    value: float | int | None = None
    client_ts: str | None = Field(default=None, max_length=40)

    @field_validator("event_id", "list_id", "type", "client_ts")
    @classmethod
    def _no_nul(cls, v):
        if v is not None and _BAD_CHARS.search(v):
            raise ValueError("NUL character or lone surrogate")
        return v


def _err(status: int, error: str, **extra) -> JSONResponse:
    return JSONResponse({"error": error, **extra}, status_code=status)


def _client_ip(request: Request) -> str:
    # Cloudflare fronts Render and overwrites CF-Connecting-IP with the real client. The last X-Forwarded-For
    # hop changes per request there (live probe 2026-10-27), so it is only a fallback for other hosts.
    if cf := request.headers.get("cf-connecting-ip", "").strip():
        return cf
    fwd = request.headers.get("x-forwarded-for")
    if fwd and fwd.split(",")[-1].strip():
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def _forgery_reason(request: Request) -> str | None:
    """Why a state-changing /api/ request looks cross-site (CSRF), or None if it is fine.

    Cross-site HTML forms can only send urlencoded, multipart or text/plain bodies, and no CORS is enabled,
    so requiring application/json on JSON routes blocks forged posts. /api/import takes form uploads, so it
    (and DELETE) rely on the browser's Sec-Fetch-Site and Origin headers instead; all routes check them."""
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        return "cross-site request"
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
        return "cross-origin request"
    if request.method == "POST" and request.url.path != "/api/import":
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return "Content-Type must be application/json"
    return None


async def _read_capped(request: Request, cap: int) -> bytes | None:
    """The request body, or None if it is larger than cap (reading stops at the cap)."""
    cl = request.headers.get("content-length", "")
    if cl.isdigit() and int(cl) > cap:
        return None
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > cap:
            return None
    return bytes(buf)


def _json(body: bytes):
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        return None


def _text(v) -> str | None:
    if not isinstance(v, str):
        return None
    v = _BAD_CHARS.sub("", v).strip()[:MAX_FIELD]
    return v or None


def _has_bad_chars(obj) -> bool:
    """True if any string (key or value) anywhere in a parsed JSON value has NUL or a lone surrogate."""
    todo = [obj]
    while todo:  # iterative: nesting depth is only bounded by the JSON parser
        x = todo.pop()
        if isinstance(x, str):
            if _BAD_CHARS.search(x):
                return True
        elif isinstance(x, dict):
            todo.extend(x.keys())
            todo.extend(x.values())
        elif isinstance(x, list):
            todo.extend(x)
    return False


def _valid_uuid(v: str) -> bool:
    if len(v) != 36:
        return False
    try:
        return str(uuid.UUID(v)) == v
    except ValueError:
        return False


def create_app(settings: Settings, models=None, store: Store | None = None,
               rng_factory: Callable[[], random.Random] | None = None) -> FastAPI:
    models = models if models is not None else Models.load(Path(settings.artifacts_dir))
    store = store if store is not None else Store(settings.database_url)
    store.init_schema()
    if settings.purge_on_start:  # free hosts restart often, so this runs the 12-month retention rule regularly
        store.purge_inactive(datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS))
    rng_factory = rng_factory or (lambda: random.Random(secrets.randbits(64)))
    matcher = Matcher(models.tracks)
    limiter = RateLimiter(LIMITS)
    contact = (html.escape(settings.contact_email) if settings.study_open else
               "not published yet. No data is collected until it is / pas encore publié, aucune donnée "
               "n'est collectée d'ici là")
    privacy = (STATIC / "privacy.html").read_text(encoding="utf-8").replace(
        "{{CONTACT_EMAIL}}", contact).replace(
        "{{OPERATOR_NAME}}", html.escape(settings.operator_name)).replace(
        "{{CONSENT_VERSION}}", html.escape(settings.consent_version))

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    cookie_name = HOST_COOKIE if settings.secure_cookie else COOKIE

    def set_cookie(resp: Response, uid: str) -> None:
        resp.set_cookie(cookie_name, uid, max_age=COOKIE_MAX_AGE, httponly=True, samesite="lax",
                        secure=settings.secure_cookie, path="/")

    def clear_cookie(resp: Response) -> None:
        resp.delete_cookie(cookie_name, httponly=True, samesite="lax", secure=settings.secure_cookie, path="/")

    @app.middleware("http")
    async def consent_cookie(request: Request, call_next):
        api = request.url.path.startswith("/api/")
        if api and request.method not in ("GET", "HEAD", "OPTIONS") and (why := _forgery_reason(request)):
            resp = _err(403, f"Refused: {why}")
            for k, v in _HEADERS.items():
                resp.headers.setdefault(k, v)
            return resp
        # only API calls look the cookie up: pages and static files never touch the database
        raw, uid, stale = (request.cookies.get(cookie_name) if api else None), None, False
        request.state.outdated_uid = None
        if raw is not None:
            version = await run_in_threadpool(store.consent_version_of, raw) if _valid_uuid(raw) else None
            if version is None:
                stale = True  # deleted, purged or forged: no consent
            elif version == settings.consent_version and settings.study_open:
                uid = raw
                await run_in_threadpool(store.touch, uid)
            else:
                # agreed to an older notice: not consent now; kept so agreeing again keeps the same user
                request.state.outdated_uid = raw
        request.state.uid = uid
        resp = await call_next(request)
        if stale and not any(h.startswith(f"{cookie_name}=") for h in resp.headers.getlist("set-cookie")):
            clear_cookie(resp)
        for k, v in _HEADERS.items():
            resp.headers.setdefault(k, v)
        if settings.secure_cookie:  # production is https-only; local dev is plain http
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"  # revalidate (ETag) so a deploy's new app.js is picked up
        return resp

    def limited(request: Request, route: str) -> JSONResponse | None:
        key = request.state.uid or "ip:" + _client_ip(request)
        if limiter.allow(key, route, time.monotonic()):
            return None
        return JSONResponse({"error": TOO_MANY}, status_code=429, headers={"Retry-After": "60"})

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/privacy", include_in_schema=False)
    def privacy_page():
        return HTMLResponse(privacy)

    @app.post("/api/consent")
    async def consent(request: Request):
        if (r := limited(request, "consent")) is not None:
            return r
        if not settings.study_open:
            return _err(409, "The study isn't open yet. You can use the app now without logging.")
        uid = request.state.uid
        if uid is None and request.state.outdated_uid is not None:
            uid = request.state.outdated_uid
            await run_in_threadpool(store.reconsent, uid, settings.consent_version)
        elif uid is None:
            body = await _read_capped(request, 4096)
            data = _json(body) if body else None
            ref = data.get("ref") if isinstance(data, dict) else None
            ref = ref.strip() if isinstance(ref, str) else ""
            cohort = THINKALOUD if ref == THINKALOUD else "invited" if ref else "public"
            uid = await run_in_threadpool(store.create_user, cohort, settings.consent_version)
        resp = JSONResponse({"consented": True, "consent_version": settings.consent_version})
        set_cookie(resp, uid)
        return resp

    @app.get("/api/status")
    def status(request: Request):
        if (r := limited(request, "status")) is not None:
            return r
        return {"consent_version": settings.consent_version, "consented": request.state.uid is not None,
                "study_open": settings.study_open}

    @app.post("/api/decline")
    async def decline(request: Request):
        """"Use without logging": withdraws consent server-side (nothing more is logged). The cookie is kept so
        the user can still erase what was stored with DELETE /api/me."""
        if (r := limited(request, "consent")) is not None:
            return r
        uid = request.state.uid or request.state.outdated_uid
        if uid is not None:
            await run_in_threadpool(store.withdraw, uid, WITHDRAWN)
        return JSONResponse({"consented": False})

    @app.post("/api/import")
    async def import_playlist(request: Request):
        if (r := limited(request, "import")) is not None:
            return r
        body = await _read_capped(request, UPLOAD_CAP)
        if body is None:
            return _err(413, "File too large (max 1 MB)")

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        try:
            form = await Request(request.scope, receive).form(max_files=1, max_fields=5, max_part_size=UPLOAD_CAP)
        except Exception:
            return _err(400, "Couldn't read the upload")
        try:
            skipped: list[str] = []
            file, text, url = form.get("file"), form.get("text"), form.get("deezer_url")
            if isinstance(file, UploadFile):
                data = await file.read(MAX_BYTES + 1)
            elif isinstance(text, str) and text.strip():
                data = text.encode("utf-8")
            elif isinstance(url, str) and url.strip():
                data = None
                playlist = deezer_playlist_id(url)  # refuses anything but a Deezer playlist link, before any fetch
                try:
                    pairs = await run_in_threadpool(fetch_deezer, playlist)
                except (requests.RequestException, ValueError):
                    return _err(502, "Couldn't reach Deezer. Try again later or upload a file.")
            else:
                return _err(400, "Send a file, some text or a Deezer playlist link")
            if data is not None:
                if len(data) > MAX_BYTES:
                    return _err(413, "File too large (max 1 MB)")
                pairs, skipped = await run_in_threadpool(parse_playlist_detailed, data)
        except ImportFormatError as e:
            return _err(400, str(e), format_tried=e.format_tried, bad_lines=e.bad_lines)
        finally:
            await form.close()

        clean = [(a, t) for a, t in ((_text(a), _text(t)) for a, t in pairs) if a and t]
        truncated = len(clean) > MAX_SEEDS
        clean = clean[:MAX_SEEDS]
        keys = await run_in_threadpool(lambda: [matcher.match(a, t) for a, t in clean])
        songs = [{"artist": a, "title": t, "key": k} for (a, t), k in zip(clean, keys)]
        return {"songs": songs, "matched": sum(k is not None for k in keys), "total": len(songs),
                "truncated": truncated, "skipped": {"count": len(skipped), "lines": skipped[:3]}}

    @app.post("/api/recommend")
    async def recommend(request: Request):
        if (r := limited(request, "recommend")) is not None:
            return r
        body = await _read_capped(request, JSON_CAP)
        if body is None:
            return _err(413, "Too many songs")
        data = _json(body)
        songs = data.get("songs") if isinstance(data, dict) else None
        if not isinstance(songs, list):
            return _err(400, "Expected {songs: [{artist, title}]}")
        truncated = len(songs) > MAX_SEEDS
        pairs = []
        for s in songs[:MAX_SEEDS]:
            if isinstance(s, dict) and (a := _text(s.get("artist"))) and (t := _text(s.get("title"))):
                pairs.append((a, t))
        sf = data.get("storefront")
        storefront = sf.lower() if isinstance(sf, str) and len(sf) == 2 and sf.isascii() and sf.isalpha() else None
        # Stored only with a consented cookie AND log: true from the page (sent when the user agreed there). A
        # leftover cookie after "Use without logging" whose /api/decline was lost therefore stores nothing.
        uid = request.state.uid if data.get("log") is True else None

        def work():
            matched = list(dict.fromkeys(k for a, t in pairs if (k := matcher.match(a, t)) is not None))
            artists = list(dict.fromkeys(artist_of(k) for a, t in pairs if (k := track_key_v2(a, t)) is not None))
            built = build_list(matched, artists, models, settings.teams, rng_factory())
            list_id = None
            if uid is not None:
                list_id = store.save_list(uid, settings.phase, built, len(pairs), len(matched), matched, storefront)
            return built, list_id

        built, list_id = await run_in_threadpool(work)
        slots = []
        for s in built.slots:
            artist, _, title = s.track.partition("\t")
            slots.append({"position": s.position, "artist": artist, "title": title, "reason": s.reason})
        return {"list_id": list_id, "path": built.path, "banner": BANNER_POPULAR if built.path == "popular" else None,
                "truncated": truncated, "slots": slots}

    @app.post("/api/events", status_code=204)
    async def log_events(request: Request):
        # Always 204 (except 429): the browser resends batches that fail, so a 4xx here would loop forever.
        if (r := limited(request, "events")) is not None:
            return r
        uid = request.state.uid
        if uid is None:
            return Response(status_code=204)
        body = await _read_capped(request, JSON_CAP)
        data = _json(body) if body is not None else None
        items = data.get("events") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return Response(status_code=204)
        good = []
        for item in items[:MAX_EVENTS]:
            try:
                good.append(_Event.model_validate(item).model_dump())
            except ValidationError:
                continue
        if good:
            await run_in_threadpool(store.save_events, uid, good)
        return Response(status_code=204)

    @app.post("/api/survey", status_code=204)
    async def survey(request: Request):
        if (r := limited(request, "survey")) is not None:
            return r
        uid = request.state.uid
        if uid is None:
            return _err(403, "No consent: nothing was saved")
        body = await _read_capped(request, SURVEY_CAP)
        if body is None:
            return _err(400, "Answers too long")
        data = _json(body)
        answers = data.get("answers") if isinstance(data, dict) else None
        if not isinstance(answers, dict):
            return _err(400, "Expected {answers: {...}}")
        if _has_bad_chars(answers):
            return _err(400, "Answers contain invalid characters")
        await run_in_threadpool(store.save_survey, uid, answers)
        return Response(status_code=204)

    @app.delete("/api/me", status_code=204)
    async def delete_me(request: Request):
        uid = request.state.uid or request.state.outdated_uid  # outdated includes withdrawn consent
        if uid is not None:
            await run_in_threadpool(store.delete_user, uid)
        resp = Response(status_code=204)
        clear_cookie(resp)
        return resp

    return app


def app_from_env() -> FastAPI:
    """The deploy entry point. Start command (one worker; never an access log, it would record client IPs):

    `uv run --no-sync uvicorn musicrec.app.server:app_from_env --factory --host 0.0.0.0 --port $PORT
    --no-access-log --workers 1`

    The uvicorn access logger is also switched off here, so a start command without --no-access-log still
    logs no IP address."""
    logging.getLogger("uvicorn.access").disabled = True
    return create_app(Settings.from_env())
