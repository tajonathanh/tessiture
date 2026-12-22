"""`musicrec app-report`: the pre-registered verdict (spec §8.5) and the A/A gate (§8.3) from the exported log.

Team A is the incumbent (teams[0], e.g. cooc), team B the challenger (teams[1], e.g. als). Random slots and
fallback/popular lists belong to neither team. All timestamps are naive UTC."""

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import polars as pl
from scipy.stats import chisquare

N_SLOTS = 20
BOT_LISTS_PER_DAY = 50  # more than this many lists in one UTC day -> bot
BOT_FAST_CARDS = 15  # saves on more than this many cards of one list ...
BOT_FAST_SECONDS = 10  # ... each within this many seconds of the card's impression -> bot
GATE_ALPHA = 0.01
FEW_CLUSTERS = 10
NEON_FREE_BYTES = 512 * 1024 ** 2
STORAGE_WARN_SHARE = 0.70
WITHDRAWN = "withdrawn"
THINKALOUD = "thinkaloud"  # pre-registered exclusion 2: joined with ?ref=thinkaloud
ONE_SIDED_MIN = 3  # decisive lists, all won by one team: the sensitivity check for scripted fake users
FAKE_SCHEMA = {"list_id": pl.String, "user_id": pl.String, "saves_a": pl.Int64, "saves_b": pl.Int64,
               "winner": pl.String}

SCHEMA = {
    "users": {"user_id": pl.String, "created_at": pl.Datetime, "consent_at": pl.Datetime,
              "consent_version": pl.String, "cohort": pl.String, "last_active_at": pl.Datetime},
    "lists": {"list_id": pl.String, "user_id": pl.String, "created_at": pl.Datetime, "phase": pl.String,
              "path": pl.String, "n_seeds_in": pl.Int64, "n_seeds_matched": pl.Int64, "seeds": pl.String,
              "storefront": pl.String},
    "slots": {"list_id": pl.String, "position": pl.Int64, "track_key": pl.String, "source": pl.String,
              "team": pl.String, "team_first": pl.Boolean, "reason": pl.String},
    "events": {"event_id": pl.String, "list_id": pl.String, "position": pl.Int64, "user_id": pl.String,
               "type": pl.String, "value": pl.Float64, "client_ts": pl.String, "server_ts": pl.Datetime},
    "survey": {"user_id": pl.String, "answers": pl.String, "created_at": pl.Datetime},
}
CARD = ["list_id", "position"]


def _cast(df: pl.DataFrame | None, name: str) -> pl.DataFrame:
    """The table with every expected column, typed (an empty export has Null-typed columns)."""
    schema = SCHEMA[name]
    if df is None:
        return pl.DataFrame(schema=schema)
    cols = []
    for col, dtype in schema.items():
        if col not in df.columns:
            cols.append(pl.lit(None, dtype=dtype).alias(col))
        elif isinstance(dtype, pl.Datetime) or dtype == pl.Datetime:
            cols.append(pl.col(col).cast(pl.Datetime("us")))
        else:
            cols.append(pl.col(col).cast(dtype))
    return df.select(cols)


def _prep(tables: dict) -> dict[str, pl.DataFrame]:
    return {name: _cast(tables.get(name), name) for name in SCHEMA}


def _teams(teams) -> tuple[str, str]:
    a, b = teams.split(",") if isinstance(teams, str) else teams
    return a.strip(), b.strip()


# --- building blocks ---------------------------------------------------------------------------

_EPOCH = datetime(1970, 1, 1)


def parse_client_ts(value) -> datetime | None:
    """A client timestamp as naive UTC, or None. Accepts ISO 8601 with 'Z' or an offset (converted to UTC),
    naive ISO (taken as UTC), and epoch seconds or milliseconds (>= 1e11 is ms) as a number or string."""
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)):
            num = float(value)
        else:
            text = str(value).strip()
            try:
                num = float(text)
            except ValueError:
                num = None
            if num is None:
                if text.endswith(("Z", "z")):
                    text = text[:-1] + "+00:00"
                ts = datetime.fromisoformat(text)
                if ts.tzinfo is not None:
                    ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
                return ts
        if not math.isfinite(num):
            return None
        return _EPOCH + timedelta(seconds=num / 1000 if abs(num) >= 1e11 else num)
    except (ValueError, OverflowError, OSError):
        return None


def _with_clocks(ev: pl.DataFrame) -> pl.DataFrame:
    """Adds client_dt (parsed client_ts or null) and ts (client_dt, else server_ts) per event."""
    parsed = pl.Series("client_dt", [parse_client_ts(v) for v in ev["client_ts"].to_list()],
                       dtype=pl.Datetime("us"))
    return ev.with_columns(parsed).with_columns(pl.coalesce("client_dt", "server_ts").alias("ts"))


def final_saves(events: pl.DataFrame) -> pl.DataFrame:
    """(list_id, position) of the cards whose last save/unsave is a save. Order: server_ts, then the parsed
    client_ts (events sent in one batch share a server_ts; the client clock keeps their real order; an
    unparseable one sorts first), then event_id."""
    ev = _cast(events, "events").filter(pl.col("type").is_in(["save", "unsave"]) & pl.col("position").is_not_null())
    last = _with_clocks(ev).group_by(CARD).agg(
        pl.col("type").sort_by(["server_ts", "client_dt", "event_id"], nulls_last=False).last())
    return last.filter(pl.col("type") == "save").select(CARD).sort(CARD)


def bot_users(tables: dict) -> set[str]:
    """Pre-registered exclusion: > 50 lists in one UTC day (server-side list created_at), or a list with saves
    on > 15 cards each within 10 s of that card's first impression. The 10 s window uses the device clock
    (client_ts: the same device within one list), because server_ts is only as fine as the 5 s upload batch;
    an event whose client_ts can't be parsed falls back to its server_ts."""
    t = _prep(tables)
    per_day = (t["lists"].group_by("user_id", pl.col("created_at").dt.date().alias("day")).len()
               .filter(pl.col("len") > BOT_LISTS_PER_DAY))
    ev = t["events"].filter(pl.col("position").is_not_null() & pl.col("type").is_in(["impression", "save"]))
    ev = _with_clocks(ev)
    imp = ev.filter(pl.col("type") == "impression").group_by(CARD).agg(pl.col("ts").min().alias("imp_ts"))
    dt = (pl.col("ts") - pl.col("imp_ts")).dt.total_milliseconds() / 1000
    fast = (ev.filter(pl.col("type") == "save").join(imp, on=CARD)
            .filter((dt >= 0) & (dt <= BOT_FAST_SECONDS))
            .group_by("user_id", "list_id").agg(pl.col("position").n_unique().alias("cards"))
            .filter(pl.col("cards") > BOT_FAST_CARDS))
    return set(per_day["user_id"].to_list()) | set(fast["user_id"].to_list())


def thinkaloud_users(tables: dict) -> set[str]:
    u = _prep(tables)["users"]
    return set(u.filter(pl.col("cohort") == THINKALOUD)["user_id"].to_list())


def in_window(tables: dict, since: datetime | None = None, until: datetime | None = None) -> dict:
    """Only the lists created in [since, until) (naive UTC), with their slots and events. Users and survey
    answers are kept. The study window is applied before every other step."""
    t = _prep(tables)
    keep = t["lists"]
    if since is not None:
        keep = keep.filter(pl.col("created_at") >= since)
    if until is not None:
        keep = keep.filter(pl.col("created_at") < until)
    ids = keep.select("list_id")
    return t | {"lists": keep, "slots": t["slots"].join(ids, on="list_id", how="semi"),
                "events": t["events"].join(ids, on="list_id", how="semi")}


def _team_saves(t: dict) -> pl.DataFrame:
    saved = final_saves(t["events"]).join(t["slots"].select(*CARD, "team"), on=CARD)
    return saved.group_by("list_id").agg((pl.col("team") == "A").sum().alias("saves_a"),
                                         (pl.col("team") == "B").sum().alias("saves_b"))


def decisive_lists(tables: dict, phase: str, bots: set[str] | None = None) -> pl.DataFrame:
    """Model-path lists of the phase, bots and think-aloud users excluded, where the teams' final saves differ.
    winner is "B" (challenger) or "A" (incumbent)."""
    t = _prep(tables)
    bots = (bot_users(t) if bots is None else bots) | thinkaloud_users(t)
    lists = t["lists"].filter((pl.col("phase") == phase) & (pl.col("path") == "model")
                              & ~pl.col("user_id").is_in(list(bots)))
    df = (lists.select("list_id", "user_id").join(_team_saves(t), on="list_id", how="left")
          .with_columns(pl.col("saves_a", "saves_b").fill_null(0).cast(pl.Int64))
          .filter(pl.col("saves_a") != pl.col("saves_b"))
          .with_columns(pl.when(pl.col("saves_b") > pl.col("saves_a")).then(pl.lit("B")).otherwise(pl.lit("A"))
                        .alias("winner")))
    return df.select("list_id", "user_id", "saves_a", "saves_b", "winner").sort("list_id")


def _ratio_bootstrap(num: np.ndarray, den: np.ndarray, n_boot: int, seed: int) -> tuple[float, float, float]:
    """sum(num) / sum(den) with a 95% percentile CI from resampling clusters (rows) with replacement."""
    if len(den) == 0 or den.sum() == 0:
        return float("nan"), float("nan"), float("nan")
    num, den = num.astype(float), den.astype(float)
    rng = np.random.default_rng(seed)
    k, out = len(den), []
    for start in range(0, n_boot, 1000):  # chunks keep memory flat for many users
        idx = rng.integers(0, k, size=(min(1000, n_boot - start), k))
        out.append(num[idx].sum(axis=1) / den[idx].sum(axis=1))
    lo, hi = np.percentile(np.concatenate(out), [2.5, 97.5])
    return float(num.sum() / den.sum()), float(lo), float(hi)


def cluster_bootstrap(df: pl.DataFrame, n_boot: int = 10_000, seed: int = 42) -> tuple[float, float, float]:
    """(share of decisive lists won by B, lo, hi). Each resample draws users with replacement and pools all
    of their decisive lists, so lists of the same user stay together."""
    per = (df.group_by("user_id").agg((pl.col("winner") == "B").sum().alias("b"), pl.len().alias("n"))
           .sort("user_id"))
    return _ratio_bootstrap(per["b"].to_numpy(), per["n"].to_numpy(), n_boot, seed)


def _side(lo: float, hi: float) -> str | None:
    return "B" if lo > 0.5 else "A" if hi < 0.5 else None


def one_sided_users(d: pl.DataFrame) -> set[str]:
    """Users with ONE_SIDED_MIN+ decisive lists, all won by the same team. Not an exclusion: honest users can
    prefer one model. It is what scripted fake users look like (the public model zip tells a script which team
    placed each card), so the report shows whether the verdict survives without them."""
    per = d.group_by("user_id").agg(pl.len().alias("n"), pl.col("winner").n_unique().alias("sides"))
    return set(per.filter((pl.col("n") >= ONE_SIDED_MIN) & (pl.col("sides") == 1))["user_id"].to_list())


def fragility(d: pl.DataFrame, teams, lists: int = 5, n_boot: int = 2000, seed: int = 42, cap: int = 500) -> int | None:
    """About how many scripted users (each with `lists` decisive lists, all won by one team) change the
    verdict, or None above cap. Binary search: the seeded bootstrap is only roughly monotonic in the count."""
    def side(df):
        _, lo, hi = cluster_bootstrap(df, n_boot, seed)
        return _side(lo, hi)

    def with_fakes(k, w):
        rows = [{"list_id": f"fake{i}-{j}", "user_id": f"fake{i}", "saves_a": int(w == "A"),
                 "saves_b": int(w == "B"), "winner": w} for i in range(k) for j in range(lists)]
        return pl.concat([d.select("list_id", "user_id", "saves_a", "saves_b", "winner"),
                          pl.DataFrame(rows, schema=FAKE_SCHEMA)])

    base = side(d)
    best = None
    for w in ("A", "B"):
        if w == base or side(with_fakes(cap, w)) == base:
            continue
        lo, hi = 1, cap  # side(with_fakes(hi, w)) != base
        while lo < hi:
            mid = (lo + hi) // 2
            lo, hi = (lo, mid) if side(with_fakes(mid, w)) != base else (mid + 1, hi)
        best = hi if best is None else min(best, hi)
    return best


def verdict(lo: float, hi: float, n: int, teams) -> str:
    a, b = _teams(teams)
    if n and lo > 0.5:
        return f"{b} wins"
    if n and hi < 0.5:
        return f"{a} wins"
    return f"inconclusive at N = {n}"


def _chi_balance(n_a: int, n_b: int, what: str) -> tuple[bool, str]:
    if n_a + n_b == 0:
        return False, f"no {what}"
    p = float(chisquare([n_a, n_b]).pvalue)
    share = n_a / (n_a + n_b)
    return p >= GATE_ALPHA, f"A {n_a} / B {n_b} {what} (A share {share:.3f}), chi-square p = {p:.4g}"


def aa_gate(tables: dict, phase: str = "aa", n_boot: int = 10_000, seed: int = 42) -> dict[str, tuple[bool, str]]:
    """Spec §8.3. Balance and completeness look at every list of the phase (bots included: they test the
    logging, not the users); the win rate uses the primary-metric definition."""
    t = _prep(tables)
    lists = t["lists"].filter(pl.col("phase") == phase).select("list_id")
    slots = t["slots"].join(lists, on="list_id")
    team_slots = slots.filter(pl.col("team").is_not_null())
    gate = {"slot_balance": _chi_balance((team_slots["team"] == "A").sum(), (team_slots["team"] == "B").sum(),
                                         "interleaved slots")}
    # slot_balance is 9/9 in every list by construction; the coin flip shows in who picks first each round
    first = team_slots.filter(pl.col("team_first").fill_null(False))
    gate["team_first"] = _chi_balance((first["team"] == "A").sum(), (first["team"] == "B").sum(),
                                      "rounds picked first")

    imp = t["events"].filter(pl.col("type") == "impression")
    imp_cards = imp.join(lists, on="list_id").select(CARD).unique().join(team_slots.select(*CARD, "team"), on=CARD)
    gate["impression_balance"] = _chi_balance((imp_cards["team"] == "A").sum(), (imp_cards["team"] == "B").sum(),
                                              "impressed interleaved cards")

    d = decisive_lists(t, phase)
    est, lo, hi = cluster_bootstrap(d, n_boot, seed)
    if d.height == 0:
        gate["win_rate"] = (False, "no decisive lists")
    else:
        gate["win_rate"] = (bool(lo <= 0.5 <= hi),
                            f"B won {est:.3f} of {d.height} decisive lists, 95% CI [{lo:.3f}, {hi:.3f}]")

    counts = lists.join(slots.group_by("list_id").len(), on="list_id", how="left").with_columns(
        pl.col("len").fill_null(0))
    bad = counts.filter(pl.col("len") != N_SLOTS).sort("list_id")
    other_phase = t["lists"].filter(pl.col("phase") != phase).select("list_id")
    orphans = (imp.join(other_phase, on="list_id", how="anti")
               .join(t["slots"].select(CARD), on=CARD, how="anti"))
    problems = []
    if lists.height == 0:
        problems.append("no lists")
    if bad.height:
        eg = ", ".join(f"{r['list_id']}: {r['len']}" for r in bad.head(3).iter_rows(named=True))
        problems.append(f"{bad.height} list(s) without exactly {N_SLOTS} slots (e.g. {eg})")
    if orphans.height:
        problems.append(f"{orphans.height} impression(s) without a matching slot")
    gate["log_completeness"] = (not problems, "; ".join(problems) or
                                f"{lists.height} lists with {N_SLOTS} slots each; every impression has a slot")
    return gate


# --- secondary metrics -------------------------------------------------------------------------

def _cards(t: dict, lists: pl.DataFrame) -> pl.DataFrame:
    """One row per card of the given lists: user, source, impressed, saved, no_preview, play_progress."""
    ev = t["events"].filter(pl.col("position").is_not_null())
    flag = lambda typ, name: ev.filter(pl.col("type") == typ).select(CARD).unique().with_columns(  # noqa: E731
        pl.lit(True).alias(name))
    progress = (ev.filter(pl.col("type") == "play_progress").group_by(CARD)
                .agg(pl.col("value").sum().alias("progress")))
    cards = t["slots"].join(lists.select("list_id", "user_id"), on="list_id")
    for name, df in [("impressed", flag("impression", "impressed")),
                     ("no_preview", flag("no_preview", "no_preview")),
                     ("saved", final_saves(t["events"]).with_columns(pl.lit(True).alias("saved")))]:
        cards = cards.join(df, on=CARD, how="left").with_columns(pl.col(name).fill_null(False))
    return cards.join(progress, on=CARD, how="left")


def _source_order(sources, teams) -> list[str]:
    first = [*teams, "random", "artist_fallback", "popular"]
    return [s for s in first if s in sources] + sorted(s for s in sources if s not in first)


def source_metrics(cards: pl.DataFrame, teams, n_boot: int, seed: int) -> pl.DataFrame:
    rows = []
    imp = cards.filter(pl.col("impressed"))
    for source in _source_order(set(cards["source"].to_list()), _teams(teams)):
        c = imp.filter(pl.col("source") == source)
        per = (c.group_by("user_id").agg(pl.col("saved").sum().alias("s"), pl.len().alias("n")).sort("user_id"))
        rate, lo, hi = _ratio_bootstrap(per["s"].to_numpy(), per["n"].to_numpy(), n_boot, seed)
        played = cards.filter((pl.col("source") == source) & pl.col("progress").is_not_null())["progress"]
        rows.append({"source": source, "impressed_cards": c.height, "saved_cards": int(c["saved"].sum()),
                     "save_rate": rate, "ci_lo": lo, "ci_hi": hi, "users": per.height,
                     "played_cards": played.len(),
                     "median_play_progress_s": float(played.median()) if played.len() else None,
                     "playable_share": float((~c["no_preview"]).mean()) if c.height else None})
    return pl.DataFrame(rows, schema={"source": pl.String, "impressed_cards": pl.Int64, "saved_cards": pl.Int64,
                                      "save_rate": pl.Float64, "ci_lo": pl.Float64, "ci_hi": pl.Float64,
                                      "users": pl.Int64, "played_cards": pl.Int64,
                                      "median_play_progress_s": pl.Float64, "playable_share": pl.Float64})


def position_curve(cards: pl.DataFrame) -> pl.DataFrame:
    """Random slots by list position. Their positions and tracks are drawn at random, so differences between
    rows are the layout's position effect alone. Not conditioned on impression: being seen is part of it."""
    rnd = cards.filter(pl.col("source") == "random").with_columns(
        (pl.col("saved") | pl.col("progress").is_not_null()).alias("engaged"))
    out = (rnd.group_by("position").agg(pl.len().alias("cards"), pl.col("impressed").mean().alias("seen_rate"),
                                        pl.col("engaged").mean().alias("play_or_save_rate"))
           .sort("position"))
    return pl.DataFrame({"position": range(N_SLOTS)}, schema={"position": pl.Int64}).join(
        out, on="position", how="left").with_columns(pl.col("cards").fill_null(0))


def position_chart(curve: pl.DataFrame, width: int = 24) -> list[str]:
    """Text bars from a zero baseline; full width = the largest rate, stated under the chart."""
    top = curve["play_or_save_rate"].max()
    if curve["cards"].sum() == 0 or top is None:
        return ["(no random slots yet)"]
    rows = []
    for r in curve.iter_rows(named=True):
        rate = r["play_or_save_rate"]
        bar = "█" * round(width * rate / top) if rate and top else ""
        rows.append(f"{r['position']:>2} | {bar:<{width}} {_f(rate, 2):>4}  seen {_f(r['seen_rate'], 2):>4}  "
                    f"n={r['cards']}")
    return ["```", "pos | play or save rate (random slots)", *rows, "```", "",
            f"Full bar = {_f(top, 2)}. Rows with small n are noise; a steep fall after the first rows means "
            "position, not the model, is driving engagement."]


def _split(d: pl.DataFrame, by: str, n_boot: int, seed: int) -> pl.DataFrame:
    rows = []
    for (key,), g in sorted(d.group_by(by), key=lambda kv: str(kv[0][0])):
        est, lo, hi = cluster_bootstrap(g, n_boot, seed)
        rows.append({by: key, "decisive_lists": g.height, "users": g["user_id"].n_unique(),
                     "b_win_rate": est, "ci_lo": lo, "ci_hi": hi})
    return pl.DataFrame(rows, schema={by: d.schema[by], "decisive_lists": pl.Int64, "users": pl.Int64,
                                      "b_win_rate": pl.Float64, "ci_lo": pl.Float64, "ci_hi": pl.Float64})


def resque_means(survey: pl.DataFrame) -> pl.DataFrame:
    values: dict[str, list[float]] = {}
    for raw in survey["answers"].to_list():
        try:
            answers = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            continue
        if not isinstance(answers, dict):
            continue
        for item, v in answers.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                values.setdefault(item, []).append(float(v))
    return pl.DataFrame([{"item": k, "n": len(v), "mean": float(np.mean(v))} for k, v in sorted(values.items())],
                        schema={"item": pl.String, "n": pl.Int64, "mean": pl.Float64})


# --- report ------------------------------------------------------------------------------------

def _f(x, digits=3) -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{digits}f}"


def _md_table(df: pl.DataFrame) -> list[str]:
    if df.height == 0:
        return ["(none)"]
    fmt = lambda v: _f(v) if isinstance(v, float) else ("n/a" if v is None else str(v))  # noqa: E731
    return ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns),
            *("| " + " | ".join(fmt(v) for v in r) + " |" for r in df.iter_rows())]


def write_app_report(tables: dict, out: Path, phase: str, teams, db_size_bytes: int | None = None,
                     storage_limit_bytes: int = NEON_FREE_BYTES, n_boot: int = 10_000, seed: int = 42,
                     since: datetime | None = None, until: datetime | None = None) -> Path:
    """Writes out/report.md and every table as CSV; returns the report path. since/until (naive UTC) keep only
    the lists created in [since, until), before anything else is computed."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    a, b = _teams(teams)
    t = in_window(tables, since, until)
    bots = bot_users(t)
    thinkaloud = thinkaloud_users(t)
    phase_lists = t["lists"].filter(pl.col("phase") == phase)
    lists = phase_lists.filter(~pl.col("user_id").is_in(list(bots | thinkaloud)))

    d = decisive_lists(t, phase, bots)
    stamp = lambda ts: "open" if ts is None else f"{ts:%Y-%m-%dT%H:%M}Z"  # noqa: E731
    window = ("Window: all lists (no --since / --until)" if since is None and until is None else
              f"Window: lists created from {stamp(since)} (inclusive) to {stamp(until)} (exclusive), UTC")
    est, lo, hi = cluster_bootstrap(d, n_boot, seed)
    n_users = d["user_id"].n_unique()
    start = phase_lists["created_at"].min()
    week = ((pl.col("created_at") - pl.lit(start)).dt.total_seconds() // (7 * 86_400) + 1).cast(pl.Int64)
    dl = d.join(t["lists"].select("list_id", "created_at"), on="list_id").join(
        t["users"].select("user_id", "cohort"), on="user_id", how="left")
    dl = dl.with_columns(week.alias("week") if start is not None else pl.lit(None, pl.Int64).alias("week"))
    weeks = _split(dl, "week", n_boot, seed)
    cohorts = _split(dl.with_columns(pl.col("cohort").fill_null("unknown")), "cohort", n_boot, seed)

    cards = _cards(t, lists)
    sources = source_metrics(cards, (a, b), n_boot, seed)
    curve = position_curve(cards)
    gate = aa_gate(t, phase, n_boot, seed)
    if phase != "aa":
        gate.pop("win_rate")  # A/A-only check; in the study the win rate is the result, not a sanity check
    gate_df = pl.DataFrame([{"check": k, "passed": ok, "detail": det} for k, (ok, det) in gate.items()],
                           schema={"check": pl.String, "passed": pl.Boolean, "detail": pl.String})
    survey = t["survey"].filter(~pl.col("user_id").is_in(list(bots)))
    resque = resque_means(survey)

    n_in, n_matched = lists["n_seeds_in"].sum(), lists["n_seeds_matched"].sum()
    per_user = lists.group_by("user_id").len()["len"]
    withdrawn = t["users"].filter(pl.col("consent_version") == WITHDRAWN)["user_id"]
    withdrawn_lists = lists.filter(pl.col("user_id").is_in(withdrawn.to_list())).height
    imp_cards = cards.filter(pl.col("impressed"))

    team_sources = (t["slots"].join(lists.filter(pl.col("path") == "model").select("list_id"), on="list_id")
                    .filter(pl.col("team").is_not_null()).select("team", "source").unique())
    mismatched = team_sources.filter(pl.when(pl.col("team") == "A").then(pl.col("source") != a)
                                     .otherwise(pl.col("source") != b))
    title = "A/A gate" if phase == "aa" else "Logging checks"
    L = [f"# App study report: phase `{phase}`", "",
         f"Generated {datetime.now():%Y-%m-%d %H:%M}. Team A = **{a}** (incumbent), team B = **{b}** (challenger).",
         "", f"{window}. Applied to lists.created_at before every other step.", "", f"## Primary: {b} win rate over decisive lists", "",
         f"- Decisive lists: {d.height} (model-path, team saves differ; bots and think-aloud users excluded)",
         f"- Users (clusters): {n_users}",
         f"- {b} win rate: {_f(est)}, 95% CI [{_f(lo)}, {_f(hi)}] "
         f"(user-level cluster bootstrap, {n_boot:,} resamples, seed {seed})",
         f"- **Verdict: {verdict(lo, hi, d.height, (a, b))}**"]
    one_sided = one_sided_users(d)
    d2 = d.filter(~pl.col("user_id").is_in(list(one_sided)))
    _, lo2, hi2 = cluster_bootstrap(d2, n_boot, seed)
    k = fragility(d, (a, b), n_boot=min(n_boot, 2000), seed=seed)
    L += [f"- Sensitivity, without one-sided users ({ONE_SIDED_MIN}+ decisive lists, all won by one team): "
          f"{len(one_sided)}: {verdict(lo2, hi2, d2.height, (a, b))}",
          "- Fragility: " + (f"about {k} scripted users with 5 decisive lists each, all for one team, would change "
                             "the verdict" if k is not None else "no number of scripted users up to 500 changes it")]
    if _side(lo, hi) != _side(lo2, hi2):
        L.append("- WARNING: the verdict changes without one-sided users: rule out scripted fake users "
                 "before trusting it")
    if mismatched.height:
        seen = ", ".join(f"{r['team']}={r['source']}" for r in mismatched.sort("team", "source").iter_rows(named=True))
        L.append(f"- WARNING: --teams {a},{b} does not match the logged team sources ({seen})")
    if n_users < FEW_CLUSTERS:
        L.append(f"- WARNING: {n_users} users < {FEW_CLUSTERS}: few clusters: interval may be too narrow")
    L += ["", f"## {title}", "", *_md_table(gate_df),
          "", f"**{title}: {'PASS' if gate_df['passed'].all() and gate_df.height else 'FAIL'}**", "",
          "## Exclusions and notes", "",
          f"- Bot users excluded (> {BOT_LISTS_PER_DAY} lists in a UTC day by server time, or saves on "
          f"> {BOT_FAST_CARDS} cards of one list within {BOT_FAST_SECONDS} s of the card's impression by the "
          f"device clock, server time when the client time is unreadable): {len(bots)} "
          f"({phase_lists.filter(pl.col('user_id').is_in(list(bots))).height} lists)",
          f"- Think-aloud users excluded (cohort {THINKALOUD}; their data is deleted with `musicrec purge-cohort`): "
          f"{len(thinkaloud)} ({phase_lists.filter(pl.col('user_id').is_in(list(thinkaloud))).height} lists)",
          f"- Non-model lists (artist_fallback / popular) left out of the primary metric: "
          f"{lists.filter(pl.col('path') != 'model').height}",
          f"- Users who withdrew consent later ({WITHDRAWN}): {withdrawn.len()}; their {withdrawn_lists} "
          f"pre-withdrawal lists are included",
          "", "## Secondary", "",
          "### Per source (impressed cards; save rate CI = user-level cluster bootstrap)", "",
          *_md_table(sources), "",
          "Median play_progress = median over played cards of the summed play_progress seconds.", "",
          f"- Playable share (impressed cards without no_preview): "
          f"{_f(float((~imp_cards['no_preview']).mean()) if imp_cards.height else None)}",
          f"- Seed match rate: {_f(n_matched / n_in if n_in else None)} ({n_matched} / {n_in} seeds)",
          f"- Cold-start rate (lists with path != model): "
          f"{_f(float((lists['path'] != 'model').mean()) if lists.height else None)} of {lists.height} lists",
          f"- Lists per user: mean {_f(float(per_user.mean()) if per_user.len() else None, 2)}, "
          f"median {_f(float(per_user.median()) if per_user.len() else None, 1)}, "
          f"max {per_user.max() if per_user.len() else 'n/a'} ({per_user.len()} users)",
          "", "### Week split (novelty; weeks from the phase's first list)", "",
          *_md_table(weeks.with_columns(pl.format("Week {}", pl.col("week")).alias("week"))), "",
          "### Cohort split", "", *_md_table(cohorts), "",
          "### Position bias (random slots)", "", *position_chart(curve), "",
          "### ResQue mean per item", ""]
    L += _md_table(resque) if survey.height else ["(no survey answers)"]
    L += ["", "## Storage", ""]
    if db_size_bytes is None:
        L.append("- Database size unknown (not Postgres)")
    else:
        share = db_size_bytes / storage_limit_bytes
        L.append(f"- Neon storage: {db_size_bytes / 1024 ** 2:.1f} MB of {storage_limit_bytes / 1024 ** 2:.0f} MB "
                 f"({share:.0%})")
        if share >= STORAGE_WARN_SHARE:
            L.append(f"- WARNING: Neon storage at or above {STORAGE_WARN_SHARE:.0%} of the limit")
    L += ["", "Every table is exported next to this report as CSV. No IP address is stored or exported.", ""]

    for name in SCHEMA:
        t[name].write_csv(out / f"{name}.csv")
    for name, df in [("decisive_lists", dl), ("source_metrics", sources), ("week_split", weeks),
                     ("cohort_split", cohorts), ("gate", gate_df), ("resque", resque),
                     ("position_curve", curve)]:
        df.write_csv(out / f"{name}.csv")
    report = out / "report.md"
    report.write_text("\n".join(L), encoding="utf-8")
    return report

