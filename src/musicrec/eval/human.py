"""Blind listening test: mix picks from several sources, hide where each came from."""

import random
from pathlib import Path
from urllib.parse import quote_plus

import numpy as np
import polars as pl


def _label(track: str) -> tuple[str, str]:
    artist, _, title = track.partition("\t")
    return artist, title


def make_sheet(seeds: list[list[str]], models: dict, catalogue: list[str],
               per_source: int = 5, seed: int = 42) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Each seed gets per_source picks from every model plus per_source random tracks, shuffled.
    A track already picked for a seed is never shown twice; the next pick is used instead."""
    rng = random.Random(seed)
    public, key = [], []
    for seed_no, seed_tracks in enumerate(seeds):
        used = set(seed_tracks)
        picks = []
        for source, model in models.items():
            recs = [t for t in model.recommend(seed_tracks, 500) if t not in used][:per_source]
            used.update(recs)
            picks += [(source, t) for t in recs]
        pool = [t for t in catalogue if t not in used]
        picks += [("random", t) for t in rng.sample(pool, per_source)]
        rng.shuffle(picks)
        seed_text = "; ".join(" - ".join(_label(t)) for t in seed_tracks)
        for source, track in picks:
            artist, title = _label(track)
            item_id = len(public)
            public.append({
                "item_id": item_id, "seed_no": seed_no, "seed": seed_text, "artist": artist, "title": title,
                "youtube_search_url": "https://www.youtube.com/results?search_query=" + quote_plus(f"{artist} {title}"),
                "rating": "",
            })
            key.append({"item_id": item_id, "source": source})
    return pl.DataFrame(public), pl.DataFrame(key)


def _read_sheet(path: Path) -> pl.DataFrame:
    """Accepts ',' or ';' separators (French Excel saves with ';'). The UTF-8 BOM is stripped."""
    header = path.read_text(encoding="utf-8-sig").split("\n", 1)[0]
    sep = ";" if header.count(";") > header.count(",") else ","
    return pl.read_csv(path, separator=sep, infer_schema=False, encoding="utf8-lossy")


def analyse(ratings_csv: Path, key_csv: Path, n_boot: int = 10_000, seed: int = 42) -> pl.DataFrame:
    """'save' rate per source with a 95% bootstrap confidence interval. Ratings: save / neutral / skip;
    blank ratings are counted as unrated and left out of the rate."""
    ratings = _read_sheet(ratings_csv).join(_read_sheet(key_csv), on="item_id")
    rating = pl.col("rating").fill_null("").str.strip_chars().str.to_lowercase()
    ratings = ratings.with_columns(rating.alias("rating"))
    rng = np.random.default_rng(seed)
    rows = []
    for source, group in sorted(ratings.group_by("source"), key=lambda g: g[0][0]):
        rated = group.filter(pl.col("rating") != "")
        saved = (rated["rating"] == "save").to_numpy().astype(float)
        row = {"source": source[0], "n": len(saved), "n_unrated": group.height - rated.height,
               "save_rate": None, "ci_low": None, "ci_high": None}
        if len(saved):
            boots = rng.choice(saved, size=(n_boot, len(saved)), replace=True).mean(axis=1)
            row.update(save_rate=float(saved.mean()), ci_low=float(np.percentile(boots, 2.5)),
                       ci_high=float(np.percentile(boots, 97.5)))
        rows.append(row)
    return pl.DataFrame(rows)
