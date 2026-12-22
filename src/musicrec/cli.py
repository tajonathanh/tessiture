"""musicrec download | prepare | evaluate | human-sheet | human-analyse | export-models | purge-inactive | serve
| app-report | purge-cohort | simulate-study"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

from musicrec.config import data_dir
from musicrec.data import listenbrainz as lb
from musicrec.data.apple import apple_sessions
from musicrec.data.sessionise import filter_catalogue, sessionise
from musicrec.data.split import time_split
from musicrec.eval.harness import evaluate, split_session
from musicrec.eval.human import analyse, make_sheet
from musicrec.eval.report import write_report
from musicrec.models.als import ImplicitALS
from musicrec.models.cooccurrence import CoOccurrence
from musicrec.models.item2vec import Item2Vec
from musicrec.models.popular import MostPopular

RESULTS_DIR = Path(__file__).resolve().parents[2] / "results"


def cmd_download(args) -> None:
    for url in lb.list_incremental_dumps(args.n):
        print("downloading", url)
        print("ok", lb.download(url, data_dir() / "raw"))


def cmd_prepare(args) -> None:
    d = data_dir()
    dumps = sorted((d / "raw").glob("listenbrainz-listens-dump-*.tar.zst"))
    if not dumps:
        sys.exit(f"no dumps in {d / 'raw'}; run `musicrec download` first")
    frames, totals = [], {}
    for path in dumps:
        print("parsing", path.name)
        df, counts = lb.parse_dump(path)
        frames.append(df)
        totals = {k: totals.get(k, 0) + v for k, v in counts.items()}
    listens = pl.concat(frames).unique(maintain_order=True)

    now = datetime.fromtimestamp(args.now, timezone.utc) if args.now else datetime.now(timezone.utc)
    future = listens.filter(pl.col("listened_at") > now).height
    listens = listens.filter(pl.col("listened_at") <= now)

    sessions = sessionise(listens)
    train, val, test = time_split(sessions, days=args.days)
    train = filter_catalogue(train)
    for name, df in [("train", train), ("val", val), ("test", test)]:
        df.write_parquet(d / "processed" / f"{name}.parquet")
    manifest = {
        "dumps": [p.name for p in dumps],
        "parse": totals,
        "dropped_future_listens": future,
        "listens": listens.height,
        "users": listens["user"].n_unique(),
        "sessions": {"all": sessions.height, "train": train.height, "val": val.height, "test": test.height},
        "train_tracks": train.select(pl.col("tracks").explode()).n_unique(),
        "split_days": args.days,
        "rules": {"gap_minutes": 30, "session_len": [5, 100], "min_track_sessions": 5},
    }
    (d / "processed" / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))
    print(json.dumps(manifest, indent=2, default=str))


def build_models(args) -> list:
    makers = {
        "popular": MostPopular,
        "cooc": CoOccurrence,
        "als": lambda: ImplicitALS(factors=args.als_factors, alpha=args.als_alpha),
        "item2vec": Item2Vec,
    }
    return [makers[name]() for name in args.models.split(",")]


def cmd_evaluate(args) -> None:
    processed = data_dir() / "processed"
    train = pl.read_parquet(processed / "train.parquet")
    test = pl.read_parquet(processed / f"{args.split}.parquet")
    manifest = json.loads((processed / "manifest.json").read_text())
    manifest["evaluated_split"] = args.split
    manifest["sample"] = args.sample
    apple = None
    if args.apple:
        apple, counts = apple_sessions(Path(args.apple))
        catalogue = set(train.select(pl.col("tracks").explode())["tracks"].to_list())
        plays = apple.select(pl.col("tracks").explode())["tracks"]
        counts["in_catalogue_share"] = round(plays.is_in(list(catalogue)).mean(), 4) if plays.len() else 0.0
        manifest["apple"] = counts
    rows = []
    for model in build_models(args):
        print("fitting", model.name)
        model.fit(train)
        print("evaluating", model.name)
        rows.append(evaluate(model, test, train, model.name, sample=args.sample))
        if apple is not None:
            rows.append(evaluate(model, apple, train, f"{model.name} (apple)"))
        if model.name == "als":
            manifest["als"] = {"factors": args.als_factors, "alpha": args.als_alpha}
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    write_report(rows, manifest, out)
    print((out / "report.md").read_text(encoding="utf-8"))


def cmd_human_sheet(args) -> None:
    train = pl.read_parquet(data_dir() / "processed" / "train.parquet")
    apple, _ = apple_sessions(Path(args.apple))
    if apple.height < args.n:
        sys.exit(f"only {apple.height} Apple sessions; lower --n")
    seeds = [split_session(list(t))[0] for t in apple.sample(args.n, seed=42)["tracks"]]
    args.models = args.model
    model = build_models(args)[0]
    # the baseline is co-occurrence, unless that is the model under test
    baseline = MostPopular() if model.name == "cooc" else CoOccurrence()
    for m in (model, baseline):
        print("fitting", m.name)
        m.fit(train)
    catalogue = train.select(pl.col("tracks").explode()).unique().sort("tracks")["tracks"].to_list()
    public, key = make_sheet(seeds, {"model": model, baseline.name: baseline}, catalogue,
                             per_source=args.per_source)
    out = Path(args.out) if args.out else RESULTS_DIR / "human" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    public.write_csv(out / "sheet.csv", include_bom=True)  # Excel needs the BOM to show accents
    key.write_csv(out / "key.csv")
    print(f"sheet: {out / 'sheet.csv'}  (share this; fill 'rating' with save / neutral / skip)")
    print(f"key:   {out / 'key.csv'}  (keep this hidden until ratings are in)")


def cmd_human_analyse(args) -> None:
    ratings = Path(args.ratings)
    result = analyse(ratings, Path(args.key))
    result.write_csv(ratings.parent / "analysis.csv")
    print(result)


def cmd_export_models(args) -> None:
    import tracemalloc

    from musicrec.app.artifacts import Models, export_artifacts
    from musicrec.app.matching import artist_of, rekey

    train = pl.read_parquet(data_dir() / "processed" / "train.parquet")
    out = Path(args.out) if args.out else data_dir() / "artifacts"
    manifest = export_artifacts(train, out, als_factors=args.als_factors, als_alpha=args.als_alpha)
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"artefacts: {manifest['bytes'] / 1e6:.1f} MB on disk")

    queries = [[k for k in map(rekey, t[:20]) if k] for t in train.sample(5, seed=0)["tracks"]]
    tracemalloc.start()
    models = Models.load(out)
    for seeds in queries:
        for team in ("cooc", "als"):
            ranked = models.rank(team, seeds, 200)
        if ranked and seeds:
            models.top_seed(seeds, ranked[0])
        models.artist_rank([artist_of(s) for s in seeds], 10)
        models.popular(set(seeds), 20)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"load + 5 queries: tracemalloc peak {peak / 1e6:.1f} MB")


def cmd_purge_inactive(args) -> None:
    from datetime import timedelta

    from musicrec.app.store import Store

    before = datetime.now(timezone.utc) - timedelta(days=args.months * 365.25 / 12)
    n = Store(args.db).purge_inactive(before)
    print(f"purged {n} users inactive since before {before:%Y-%m-%d}")


def cmd_purge_cohort(args) -> None:
    from musicrec.app.store import Store

    if args.cohort != "thinkaloud" and not args.yes:
        sys.exit(f"--cohort {args.cohort} deletes real study participants; add --yes if you mean it")
    n = Store(args.db).purge_cohort(args.cohort)
    print(f"purged {n} users of cohort {args.cohort!r} and all their rows")


def cmd_fetch_artifacts(args) -> None:
    from musicrec.app import fetch_artifacts as fa

    manifest = fa.fetch_artifacts(args.url, Path(args.dest), args.sha256)
    print(f"fetched and verified {len(manifest['files'])} artefact files into {args.dest}")


def _utc(text: str) -> datetime:
    """An ISO 8601 timestamp ('Z' or an offset; naive = UTC) as naive UTC."""
    try:
        ts = datetime.fromisoformat(text.strip()[:-1] + "+00:00" if text.strip().endswith(("Z", "z")) else text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO timestamp: {text!r} (e.g. 2026-11-02T09:00Z)") from None
    return ts.astimezone(timezone.utc).replace(tzinfo=None) if ts.tzinfo else ts


def cmd_app_report(args) -> None:
    from musicrec.app.store import Store
    from musicrec.study.report import write_app_report

    store = Store(args.db)
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    report = write_app_report(store.export_tables(), out, args.phase, args.teams,
                              db_size_bytes=store.db_size_bytes(), n_boot=args.n_boot,
                              since=args.since, until=args.until)
    print(report.read_text(encoding="utf-8"))


def cmd_simulate_study(args) -> None:
    from musicrec.study.simulate import power

    users = [int(x) for x in args.users.split(",")]
    lists = [int(x) for x in args.lists.split(",")]
    print(f"power to detect an ALS win rate of {args.win_rate} ({args.sims} sims per cell, user sd {args.user_sd}, "
          f"{'uneven' if args.uneven else 'equal'} lists per user)")
    print("users/lists | " + " | ".join(f"{k:>5}" for k in lists))
    for u in users:
        cells = [power(u, k, args.win_rate, args.sims, args.seed, args.user_sd, args.uneven) for k in lists]
        print(f"{u:>13} | " + " | ".join(f"{c:5.2f}" for c in cells), flush=True)


def cmd_serve(args) -> None:
    import uvicorn

    from musicrec.app.server import Settings, create_app

    # on your own machine the page is plain http: no Secure cookie, no HSTS, and no operator to name in the notice
    local = args.host in ("127.0.0.1", "localhost", "::1")
    try:
        s = Settings.from_env(artifacts_dir=args.artifacts, database_url=args.db,
                              secure_cookie=False if local else None)
    except ValueError as e:
        sys.exit(f"{e} (--artifacts / --db also work; OPERATOR_NAME is required unless --host is local)")
    # no access log: it would write client IP addresses
    uvicorn.run(create_app(s), host=args.host, port=args.port, access_log=False)


def main(argv: list[str] | None = None) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="musicrec")
    sub = p.add_subparsers(required=True)

    s = sub.add_parser("download", help="fetch the newest ListenBrainz incremental dumps")
    s.add_argument("--n", type=int, default=1, help="number of non-empty dumps")
    s.set_defaults(func=cmd_download)

    s = sub.add_parser("prepare", help="parse dumps into train/val/test sessions")
    s.add_argument("--days", type=int, default=7, help="length of the test and val windows")
    s.add_argument("--now", type=int, help="epoch seconds; listens after this are dropped (default: now)")
    s.set_defaults(func=cmd_prepare)

    s = sub.add_parser("evaluate", help="fit models and score them")
    s.add_argument("--models", default="popular,cooc,als,item2vec")
    s.add_argument("--split", choices=["val", "test"], default="val")
    s.add_argument("--sample", type=int, default=None, help="max test sessions to score")
    s.add_argument("--als-factors", type=int, default=128)
    s.add_argument("--als-alpha", type=float, default=40.0)
    s.add_argument("--apple", help="path to 'Apple Music Play Activity.csv'; also scores your own sessions")
    s.add_argument("--out", default=str(RESULTS_DIR))
    s.set_defaults(func=cmd_evaluate)

    s = sub.add_parser("human-sheet", help="blind listening-test sheet from your Apple sessions")
    s.add_argument("--apple", required=True)
    s.add_argument("--model", default="item2vec", choices=["popular", "cooc", "als", "item2vec"])
    s.add_argument("--n", type=int, default=10, help="number of seed sessions")
    s.add_argument("--per-source", type=int, default=5)
    s.add_argument("--als-factors", type=int, default=256)
    s.add_argument("--als-alpha", type=float, default=100.0)
    s.add_argument("--out")
    s.set_defaults(func=cmd_human_sheet)

    s = sub.add_parser("human-analyse", help="save rate per source with 95% bootstrap CI")
    s.add_argument("ratings", help="the sheet with the 'rating' column filled in (one row per rating)")
    s.add_argument("--key", required=True)
    s.set_defaults(func=cmd_human_analyse)

    s = sub.add_parser("export-models", help="export cooc + ALS as numpy artefacts for the web app")
    s.add_argument("--out", help="output directory (default: <data dir>/artifacts)")
    s.add_argument("--als-factors", type=int, default=256)
    s.add_argument("--als-alpha", type=float, default=100.0)
    s.set_defaults(func=cmd_export_models)

    s = sub.add_parser("purge-inactive", help="delete users (and all their rows) inactive for N months")
    s.add_argument("--db", required=True, help="database URL (sqlite:///... or postgresql://...)")
    s.add_argument("--months", type=int, default=12)
    s.set_defaults(func=cmd_purge_inactive)

    s = sub.add_parser("app-report", help="study verdict, A/A gate and CSV export from the app log")
    s.add_argument("--db", required=True, help="database URL (sqlite:///... or postgresql://...)")
    s.add_argument("--phase", choices=["aa", "study", "post"], required=True)
    s.add_argument("--teams", default="cooc,als", help="team A (incumbent),team B (challenger)")
    s.add_argument("--out", default=str(RESULTS_DIR / "app"))
    s.add_argument("--n-boot", type=int, default=10_000, help="bootstrap resamples")
    s.add_argument("--since", type=_utc, help="UTC ISO timestamp: only lists created at or after it")
    s.add_argument("--until", type=_utc, help="UTC ISO timestamp: only lists created before it")
    s.set_defaults(func=cmd_app_report)

    s = sub.add_parser("purge-cohort", help="delete every user of a cohort (e.g. thinkaloud) and all their rows")
    s.add_argument("--db", required=True, help="database URL (sqlite:///... or postgresql://...)")
    s.add_argument("--cohort", required=True, choices=["thinkaloud", "invited", "public"])
    s.add_argument("--yes", action="store_true", help="required for any cohort other than thinkaloud")
    s.set_defaults(func=cmd_purge_cohort)

    s = sub.add_parser("fetch-artifacts", help="download the model artefacts zip and verify it (deploy builds)")
    s.add_argument("url")
    s.add_argument("dest")
    s.add_argument("--sha256", required=True, help="the zip's own sha256, pinned outside it")
    s.set_defaults(func=cmd_fetch_artifacts)

    s = sub.add_parser("simulate-study", help="power of the pre-registered test for users x lists")
    s.add_argument("--users", default="5,10,20,40")
    s.add_argument("--lists", default="5,10,20")
    s.add_argument("--win-rate", type=float, default=0.65)
    s.add_argument("--sims", type=int, default=200)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--user-sd", type=float, default=0.1, help="sd of the users' personal win probability")
    s.add_argument("--uneven", action="store_true", help="lists per user = 1 + Poisson(lists - 1)")
    s.set_defaults(func=cmd_simulate_study)

    s = sub.add_parser("serve", help="run the web app")
    s.add_argument("--artifacts", help="model artefacts directory (default: $ARTIFACTS_DIR)")
    s.add_argument("--db", help="database URL (default: $DATABASE_URL)")
    s.add_argument("--host", default="127.0.0.1", help="any non-local address turns the https production rules on")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_serve)

    args = p.parse_args(argv)
    args.func(args)
