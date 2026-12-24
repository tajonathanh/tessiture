# Tessiture

Playlist-continuation recommender: Python 3.12 package `musicrec`, FastAPI backend, vanilla JS front end in `src/musicrec/app/static/`. The app's display name is "which one?". Overview and layout: `README.md`.

## Commands

- `uv sync`: install. If `uv` is not on the PATH, use `python -m uv`, or run the tools in `.venv/Scripts/` directly.
- `uv run pytest -q`: full suite, about 1 min
- `uv run pytest -q tests/test_<module>.py`: one module
- `uv run musicrec --help`: every command

## Rules

- `docs/preregistration.md` fixes the study protocol. Never change its rules, or the code that applies them, without asking.
- Nothing is logged without consent, and IP addresses are never stored or logged.
- Read `docs/security/threat-model.md` before touching a route, cookies, consent or storage.
- Interface strings live in `static/i18n.js`, in English and French. Change both.
- Never read or print `.env.local`. Never point a local run at the production database.
- Model artefacts are pinned by commit and SHA-256 in `render.yaml`.

## Before saying it is done

For any change to the app, follow the `verify` skill. A push to `main` may trigger a Render deploy.
