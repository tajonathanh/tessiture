# which one?

A music recommender that continues a playlist. Paste or import a playlist from any service and get 20 tracks to try next, with previews and a link to open each one in Apple Music.

The repository and the URL keep the project's first name, Tessiture.

Live demo: https://tessiture-khns.onrender.com (it runs on Render's free tier, so the first load can take about 30 s while the instance wakes up).

The models are trained on public [ListenBrainz](https://listenbrainz.org) listening data (CC0). The web app doubles as an experiment that compares two models on real users through interleaving, under a pre-registered protocol.

## Results (offline evaluation)

Data: ListenBrainz dump 2744, 7.48M listens split into 247,597 listening sessions. Test set: 5,000 sessions from the last 7 days. Each model sees the start of a session and must predict the rest.

| Model | R-precision | NDCG@10 | Recall@50 | Long-tail share |
|---|---|---|---|---|
| Most popular (baseline) | 0.0003 | 0.0003 | 0.003 | 0.00 |
| **Item co-occurrence** | **0.026** | **0.036** | **0.061** | 0.40 |
| ALS (256 factors, α = 100) | 0.016 | 0.023 | 0.056 | 0.34 |
| item2vec | 0.016 | 0.022 | 0.040 | 0.62 |

Co-occurrence is the most accurate, and item2vec recommends the most long-tail music. 35% of test sessions start with no track the models know, and every model scores close to zero for niche listeners. The full report, with mainstream/niche splits, novelty and coverage, is in [`results/`](results/).

## How it works

1. `download` fetches ListenBrainz dumps. `prepare` parses them, cuts listens into sessions (30-minute gaps, 5 to 100 tracks) and splits train and test by time. Tracks are keyed by normalised artist + title, because only 2.4% of listens carry a MusicBrainz ID.
2. Four models share one interface in [`src/musicrec/models/`](src/musicrec/models/): popularity, item co-occurrence, ALS ([`implicit`](https://github.com/benfred/implicit)) and item2vec ([`gensim`](https://radimrehurek.com/gensim/)).
3. `evaluate` scores every model with the same harness: R-precision, NDCG@10, Recall@50, novelty, coverage and long-tail share.
4. The web app has a FastAPI backend and a vanilla JS mobile front end. Playlists come in from a file, pasted text, a Deezer link or an iTunes search. Each list of 20 picks interleaves two models (team-draft) and adds 2 random tracks.
5. In the online study, users' saves decide which model wins, under the rules in [`docs/preregistration.md`](docs/preregistration.md). An A/A phase checks the pipeline first, and the verdict uses a user-level cluster bootstrap. `simulate-study` estimates the statistical power beforehand.

## Engineering

About 20 pytest modules cover data parsing, metrics, models, importers, the API and the store.

CI runs on GitHub Actions, with every action pinned to a commit SHA. It runs the tests, Ruff, `pip-audit` on runtime dependencies, Bandit and Semgrep (OWASP Top 10) static analysis and a secret scan. An OWASP ZAP baseline scan can be run on demand against a deployed instance.

The security and privacy documents are a [threat model](docs/security/threat-model.md), a [DPIA](docs/security/dpia.md), an [OWASP ASVS checklist](docs/security/asvs.md), a [breach runbook](docs/security/breach-runbook.md) and a least-privilege [database role](docs/security/neon-app-role.sql). The app does not store IP addresses, logs nothing without consent, and purges inactive users.

Model artefacts live in [`tessiture-models`](https://github.com/tajonathanh/tessiture-models). The deploy pins them to a commit and checks them against a SHA-256 hash at build time.

Stack: Python 3.12, Polars, NumPy/SciPy, implicit, gensim, FastAPI, SQLAlchemy, Postgres ([Neon](https://neon.tech)), Render, uv.

## Run it locally

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest -q            # run the tests
uv run musicrec --help      # list every command
```

Train and evaluate (the dumps take a few GB; set `MUSICREC_DATA` to choose where they go, default `~/musicrec-data`):

```bash
uv run musicrec download
uv run musicrec prepare
uv run musicrec evaluate --split test --sample 5000 --als-factors 256 --als-alpha 100
```

Run the web app with the published model artefacts and a local SQLite database:

```bash
uv run musicrec fetch-artifacts https://github.com/tajonathanh/tessiture-models/raw/f7d12ccc352745d29102cbdb09ede0f4b6cfa8ad/models-v1.zip artifacts --sha256 82a465027c75f035fac8083c56e4eb3bbdacc737658907fc66202de8d510ec63
uv run musicrec serve --artifacts artifacts --db sqlite:///app.db
```

Then open http://127.0.0.1:8000.

## Project layout

```
src/musicrec/
  data/      ListenBrainz and Apple Music parsing, sessions, train/test split
  models/    popular, co-occurrence, ALS, item2vec
  eval/      metrics, evaluation harness, reports, blind listening test
  app/       FastAPI server, importers, track matching, storage, static front end
  study/     online study report and power simulation
  cli.py     the `musicrec` command
tests/       pytest suite
docs/        pre-registration, security and privacy documents, design notes
```

## Data and credits

- Listening data: [ListenBrainz](https://listenbrainz.org) dumps, CC0. The derived model artefacts contain no personal data.
- Fonts: Nunito Sans and Varela Round, SIL Open Font License (licence files in `src/musicrec/app/static/fonts/`).
- Apple Music is a trademark of Apple Inc. This project is not affiliated with Apple.

## License

[MIT](LICENSE)
