---
type: threat-model
created: 2026-10-27
tags: [project, music, security]
---

# Threat model: Tessiture

Method: Shostack's four questions (what are we working on, what can go wrong, what do we do about it, did we do
a good job), STRIDE per element of the data-flow diagram, and abuse cases. Evidence for each control is in
[asvs.md](asvs.md). Review again before the study opens and after any change to a trust boundary.

## 1. What are we working on

### Assets, most valuable first

1. **Validity of the study result** (cooc vs ALS). It is the reason the app exists. One person can fake it.
2. **Participants' data**: pseudonymous research data under GDPR (songs, taps, survey answers), keyed by a
   random cookie id. Music taste can hint at sensitive traits, so treat it as personal data, not trivia.
3. **Availability** of a free 512 MB Render instance and a 512 MB Neon database.
4. **The operator's accounts**: GitHub (both repos), Render, Neon. Whoever holds them holds everything above.

### Data flow and trust boundaries

```mermaid
flowchart LR
  subgraph Internet["untrusted"]
    B[Browser: app.js, localStorage]
    A[Attacker / script]
  end
  subgraph Edge["Cloudflare (Render's edge)"]
    CF[TLS, CF-Connecting-IP]
  end
  subgraph Render["Render, Frankfurt"]
    API[FastAPI, 1 worker, in-memory rate limiter]
  end
  subgraph Neon["Neon, eu-central-1"]
    DB[(Postgres: users, lists, slots, events, survey)]
  end
  GH[GitHub: tessiture-models zip]
  DZ[api.deezer.com]
  IT[iTunes search, mzstatic, previews]
  B -- HTTPS --> CF --> API
  A -- HTTPS --> CF
  API -- TLS, app role --> DB
  API -- build only, pinned sha256 --> GH
  API -- playlist id only --> DZ
  B -- direct, never via us --> IT
```

Boundaries: browser to edge (everything from the client is hostile), edge to app (only headers the edge
overwrites are trusted), app to database (credential), build to GitHub (code and model integrity).

## 2. What can go wrong (STRIDE)

| Element | Threat | Concrete case | Control | Status |
|---|---|---|---|---|
| Browser → API | **S**poofing | Forge another user's `uid` | uuid4 (122 random bits), HttpOnly, `__Host-` prefix, SameSite=Lax | done |
| Browser → API | **T**ampering | Cross-site form posts consent or deletes data | Sec-Fetch-Site and Origin checks, JSON-only bodies | done (tests) |
| Rate limiter | **D**oS / **S**poofing | Fresh X-Forwarded-For per request gets a fresh budget | Key on CF-Connecting-IP | **fixed 2026-10-27**: live probe showed the limiter never fired |
| /api/import | **D**oS | Huge upload, zip bomb, slow Deezer | 1 MB cap before parsing, 2000 lines, 200 seeds, 10 s timeout, text formats only | done |
| /api/import → Deezer | SSRF | Make the server fetch an internal URL | Only the numeric playlist id is used; host is fixed; `next` must stay on api.deezer.com; redirects not followed | **redirects fixed 2026-10-27** |
| Build → GitHub | **T**ampering | Push a new model zip with a matching manifest | Zip sha256 pinned in render.yaml, URL pinned to a commit | **fixed 2026-10-27** (needs dashboard change) |
| Build → PyPI | **T**ampering | Malicious or vulnerable dependency | `uv sync --frozen` (hashes in uv.lock), pip-audit in CI, Dependabot | CI added |
| API → Neon | **E**levation | A bug or injection runs DDL or reads other DBs | SQLAlchemy Core only (no string SQL from input); **app role is `neondb_owner` today** | **open: needs the app role** |
| Database | **I**nformation disclosure | Leak of research data | No IPs, no names, EU region, 12-month purge, delete-my-data | done; breach runbook added |
| Logs | **R**epudiation / **I** | Logs leak IPs, or nothing shows an attack | No access log; errors only. Detection is rate-limit 429s and the report's checks | accepted, see A09 note |
| Study | **T**ampering (Sybil) | A script makes fresh cookies, re-consents, saves only one team's cards (the public zip tells it which) | Pre-registered bot rule, **plus** one-sided sensitivity check and fragility count in the report | **added 2026-10-27** |
| Accounts | **S**poofing | Phished GitHub/Render/Neon login | 2FA, scoped tokens | **to confirm by the operator** |

### Abuse cases worth naming

- **Sybil vote stuffing.** With 30 honest users and no real effect, about **6** scripted users with 5 lists
  each flip the verdict; a strong real effect (0.78) takes about 18 (`fragility()`, tested). The bot rules do not
  catch a paced script (test `test_paced_sybils_evade_the_bot_rules_and_flip_the_verdict`). No anonymous web
  study can prevent this; the defence is to make it visible: the report prints the fragility and warns when
  the verdict depends on one-sided users.
- **Budget burn.** A script calling /api/recommend keeps the free instance busy. The rate limiter now keys on
  the real client; a botnet still wins, and the answer to that is Render's suspend, not code.
- **Consent-cookie planting** from a sibling `*.onrender.com` app: blocked by the `__Host-` prefix.

## 3. What are we doing about it

See the status column. Open items, ranked:

1. Switch the app to a least-privilege Neon role ([neon-app-role.sql](neon-app-role.sql)). Operator approval needed.
2. Update the Render dashboard build command and env (`ARTIFACTS_SHA256`, commit-pinned `ARTIFACTS_URL`) **before**
   merging, or the build fails closed and the old deploy keeps running.
3. Confirm 2FA on GitHub, Render, Neon; GitHub token scopes.
4. After deploy, run `scripts/probe_live.sh` to prove the rate limiter, HSTS and the cookie live.

## 4. Did we do a good job

Outside evidence, not our say-so: CI (tests, pip-audit, bandit, semgrep, gitleaks over full history), a ZAP
baseline run (`zap-baseline` workflow), the live probe, the DPO's review of [dpia.md](dpia.md), and an
invited classmate with one hour and this document as scope.
