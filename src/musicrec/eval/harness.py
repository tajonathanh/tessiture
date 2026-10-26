"""Hide the end of each test session and score what a model recommends."""

import math

import polars as pl

from musicrec.eval import metrics as m

SEED_SHARE = 0.75
K = 500
HEAD_SHARE = 0.10
ACCURACY = {
    "r_precision": lambda recs, hidden: m.r_precision(recs, hidden),
    "ndcg@10": lambda recs, hidden: m.ndcg_at_k(recs, hidden, 10),
    "recall@50": lambda recs, hidden: m.recall_at_k(recs, hidden, 50),
}


def split_session(tracks: list[str]) -> tuple[list[str], set[str]]:
    n_seed = max(1, int(len(tracks) * SEED_SHARE))
    return tracks[:n_seed], set(tracks[n_seed:])


def popularity(train: pl.DataFrame) -> dict[str, float]:
    """Share of training sessions that contain each track."""
    counts = train.select(pl.col("tracks").explode()).group_by("tracks").len()
    return dict(zip(counts["tracks"], (counts["len"] / train.height).to_list()))


def evaluate(model, test: pl.DataFrame, train: pl.DataFrame, label: str,
             sample: int | None = None, seed: int = 42) -> dict:
    """Unknown hidden tracks count as misses. `sample` caps the number of test sessions scored."""
    if sample is not None and test.height > sample:
        test = test.sample(sample, seed=seed)
    pop = popularity(train)
    n_head = math.ceil(len(pop) * HEAD_SHARE)
    head = set(sorted(pop, key=lambda t: (-pop[t], t))[:n_head])

    rows, all_recs = [], []
    n_skipped = n_fallback = 0
    for user, tracks in zip(test["user"], test["tracks"]):
        seeds, hidden = split_session(list(tracks))
        if not hidden:
            n_skipped += 1
            continue
        if not any(model.knows(s) for s in seeds):
            n_fallback += 1
        recs = model.recommend(seeds, K)
        all_recs.append(recs)
        row = {"user": user, **{name: f(recs, hidden) for name, f in ACCURACY.items()}}
        row["novelty"] = m.novelty(recs, pop)
        row["long_tail_share"] = m.long_tail_share(recs, head)
        row["mainstream"] = sum(pop.get(t, 0.0) for t in tracks) / len(tracks)
        rows.append(row)

    result = {"model": label, "n_sessions": len(rows), "n_skipped": n_skipped, "n_fallback": n_fallback}
    if not rows:
        return result
    df = pl.DataFrame(rows)
    for col in [*ACCURACY, "novelty", "long_tail_share"]:
        result[col] = df[col].mean()
    result["coverage"] = m.coverage(all_recs, len(pop))

    # users ranked by how popular their tracks are: top third vs bottom third
    users = df.group_by("user").agg(pl.col("mainstream").mean()).sort("mainstream", "user", descending=True)
    third = max(1, users.height // 3)
    groups = {"mainstream": users.head(third)["user"], "niche": users.tail(third)["user"]}
    for group, members in groups.items():
        sub = df.filter(pl.col("user").is_in(members.implode()))
        for col in ACCURACY:
            result[f"{col}_{group}"] = sub[col].mean()
    return result
