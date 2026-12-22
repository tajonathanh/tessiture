---
type: security-verification
created: 2026-10-27
tags: [project, music, security, asvs]
---

# OWASP ASVS 5.0.0 verification

Target: **Level 1 in full, plus the Level 2 items that apply** to a cookie-pseudonymous research app with no
accounts. Requirement text: github.com/OWASP/ASVS, `5.0/en`. Chapters that do not apply: V6 authentication,
V9 tokens, V10 OAuth, V11 own cryptography, V17 WebRTC (no logins, no tokens, no crypto of our own).

Status: **met** (evidence given), **gap** (open, with the plan), **n/a** (why).

## Level 1

| ID | Requirement (short) | Status | Evidence |
|---|---|---|---|
| 2.1.1 | Input rules documented | met | `importers.py` (formats, MAX_BYTES, MAX_LINES, MAX_SEEDS), `server.py` caps (UPLOAD_CAP, JSON_CAP, SURVEY_CAP, MAX_FIELD, MAX_EVENTS) |
| 2.2.1 | Positive input validation | met | `_clean_event` in `store.py`, storefront `[a-z]{2}`, `_valid_uuid`, Deezer URL regex; tests in `test_server.py`, `test_importers.py` |
| 2.2.2 | Validation server-side | met | All checks in `server.py`; the page's checks are UX only |
| 2.3.1 | Business flow order | met | Nothing is stored without a valid consent cookie for the current notice version (middleware) |
| 3.2.1 | No rendering in the wrong context | met | API answers JSON with `nosniff`; pages are static files |
| 3.2.2 | Text rendered as text | met | `app.js` builds cards with `textContent`; CSP has no `unsafe-inline` (`test_csp_header_on_pages_and_api`) |
| 3.3.1 | Cookie Secure + `__Host-`/`__Secure-` prefix | **met 2026-10-27** | `__Host-uid` in production (`test_production_cookie_uses_host_prefix`); was `uid` |
| 3.4.1 | HSTS on all responses, max-age >= 1 year | **met 2026-10-27** | `test_hsts_only_in_production`; the live app had none. Seen live on `/api/status` 2026-12-22 (`scripts/probe_live.sh`) |
| 3.4.2 | CORS origin fixed | met | No CORS middleware: no `Access-Control-Allow-Origin` at all |
| 3.5.1 | Cross-origin requests to sensitive functions blocked without preflight | met | `_forgery_reason`: Sec-Fetch-Site, Origin, JSON-only bodies (`test_cross_site_*`) |
| 3.5.3 | State changes not on GET | met | Consent, import, recommend, events, survey are POST; delete is DELETE |
| 4.1.1 | Correct Content-Type | met | FastAPI JSONResponse / FileResponse |
| 5.2.1 | File size limits | met | 1 MB cap enforced while streaming, before parsing (`_read_capped`) |
| 5.2.2 | File type checked | met | Uploads are parsed as text (CSV/TSV/lines) only; nothing is stored or executed |
| 5.3.1, 5.3.2 | Uploaded files not executed; no user paths | met | Uploads are never written to disk |
| 7.2.1 | Session checked server-side | met | Middleware looks the cookie up in Postgres on every API call |
| 7.2.3 | Reference token from a CSPRNG | met | `uuid.uuid4()` (os.urandom) in `Store.create_user` |
| 7.2.4 | New token on "login" | met | Consent creates a new id; re-consent of an outdated notice keeps the id on purpose (documented in `server.py`) |
| 7.4.1, 7.4.2 | Termination is final | met | "Delete my data" removes the user row; the cookie is then stale and cleared (`test_*delete*`) |
| 12.1.1, 12.2.1, 12.2.2 | TLS 1.2+, no fallback, public certs | met | Render/Cloudflare edge; http 301 to https (probe 2026-10-27) |
| 13.4.1 | No .git exposed | met | Only `/`, `/privacy`, `/static/*`, `/api/*` are routed |
| 14.2.1 | No sensitive data in URLs | met | The id is a cookie; payloads are bodies |
| 14.3.1 | Client data cleared on termination | met | `app.js` removes its consent, queue and saved-songs keys after a successful delete (`deleteMyData`) |
| 15.1.1 | Remediation time frames documented | **met 2026-10-27** | Policy below |
| 15.2.1 | Components within those time frames | met | pip-audit 2026-10-27: no known vulnerabilities; CI re-checks every push |
| 15.3.1 | Only required fields returned | met | Responses never include the team that placed a card |

## Level 2 (the ones that apply)

| ID | Requirement (short) | Status | Evidence |
|---|---|---|---|
| 2.4.1 | Anti-automation | **met 2026-10-27** | Per-route limits; were ineffective in production (62 calls, no 429), now keyed on CF-Connecting-IP (IPv6 by /64 since 2026-12-22). Sybil risk is handled statistically (threat model) |
| 3.4.3 to 3.4.6 | CSP, nosniff, Referrer-Policy, frame-ancestors | met | `_HEADERS` on every response (live headers checked 2026-10-27). `object-src`, `base-uri` and `form-action` added 2026-12-22 (`test_csp_header_on_pages_and_api`) |
| 4.1.3, 15.3.4 | Proxy headers can't be forged by the client | **met 2026-12-22** | `_client_ip` trusts only CF-Connecting-IP. Live (`probe_live.sh`): Cloudflare refuses a request that forges it (403), and a forged X-Forwarded-For stays limited (429) |
| 5.2.3 | Archive size limits | met | The only archive is the build-time model zip, now pinned by hash (trusted input) |
| 7.3.1, 7.3.2 | Inactivity and absolute lifetime | met (documented decision) | Not an authenticated session: a consent pseudonym. Cookie 400 days; server deletes users inactive 12 months (`RETENTION_DAYS`) |
| 12.3.1, 12.3.2 | TLS to backends, certs validated | met | DATABASE_URL carries `sslmode=require`; `requests` verifies certificates by default |
| 13.2.3 | No default credentials between components | **met 2026-12-22** | The app connects with the SQL-created role `tessiture_rw`, verified 2026-10-27: no admin flags, not in neon_superuser, CREATE TABLE denied ([neon-app-role.sql](neon-app-role.sql)) |
| 13.2.4, 13.2.5 | Outbound allowlist | met | Only api.deezer.com (fixed host, numeric id), and GitHub at build time |
| 13.3.1, 13.3.2 | Secrets managed, least privilege | **met 2026-12-22** | DATABASE_URL lives in Render's env (not in git; gitleaks in CI). Least-privilege role: see 13.2.3 |
| 13.4.2, 13.4.5 | No debug, no exposed docs | met | `docs_url=None, redoc_url=None, openapi_url=None`; uvicorn without `--reload` |
| 14.1.1, 14.1.2 | Data classified, with rules | met | Classification below |
| 15.1.2 | Component inventory | met | `uv.lock` (hashed, frozen at build); Dependabot |
| 15.1.3, 15.2.2 | Expensive functions identified and guarded | met | Import (parse + match) and recommend: size caps and the tightest rate limits |
| 15.3.2 | Outbound calls don't follow redirects | **met 2026-10-27** | `fetch_deezer(..., allow_redirects=False)` (`test_deezer_redirects_are_not_followed`) |
| 15.3.3 | No mass assignment | met | Explicit fields only (`_clean_event`, `_text`) |
| 16.1.1 | Logging inventory | met | Below |

## Policies the standard asks to write down

**Remediation time frames (15.1.1).** A known vulnerability in a runtime dependency: critical or high, fixed or
mitigated within 7 days; medium within 30; low at the next Dependabot batch. CI fails on any known
vulnerability, so a new advisory blocks merges until it is triaged.

**Data classification (14.1.1).**

| Class | Data | Rules |
|---|---|---|
| Secret | DATABASE_URL, account credentials | Render env / Neon only, never in git (gitleaks), least-privilege role |
| Personal, pseudonymous | users, lists, slots, events, survey | EU region, TLS, deleted on request and after 12 months inactive, never logged |
| Transient | client IP | Memory only, rate-limit key for 60 s windows, never logged or stored |
| Public | model zip, code, catalogue | Integrity only (pinned hash) |

**Logging inventory (16.1.1).** Uvicorn access log: off (it would record IPs). Application logs (Render's
log stream): startup, unexpected exceptions; never request bodies, cookies or IPs. Database: research data only.
Detection relies on the study report's checks (bots, one-sided users, fragility, A/A gate) and on Render's
metrics. This is a deliberate trade-off against A09:2025: it suits a no-account study, not an app with logins.

## Tool results, 2026-10-27

- pip-audit on the runtime lock (PyPA/OSV advisories): no known vulnerabilities.
- Bandit, all severities: 4 low, none medium or high. Triage: `assert` in `artifacts.py:70,72` is offline build
  code; `random.Random` in `server.py` is seeded per request from `secrets.randbits(64)` for the interleaving
  draw, whose output is never revealed; `eval/human.py` is an offline script.
- Semgrep `p/python` + `p/owasp-top-ten` on `src`: 0 findings.
- Secret patterns over all 65 commits of this repo and both commits of tessiture-models: none
  (a local grep; gitleaks runs in CI).
