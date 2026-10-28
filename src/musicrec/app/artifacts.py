"""v1's co-occurrence and ALS models as plain numpy/scipy files, served without `implicit`.

`export_artifacts` (offline, needs `implicit`) writes the files; `Models` (online) loads them.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import polars as pl
import scipy.sparse as sp

from musicrec.app.matching import artist_of, rekey
from musicrec.models.base import top_k

FILES = ["vocab.json", "cooc_xn.npz", "popularity.npy", "als_items.npy", "als_meta.json",
         "artist_vocab.json", "artist_xn.npz", "artist_top.json"]
ARTIST_TOP = 50
_CHUNK = 8192  # rows of ALS factors upcast to float32 at a time


def rekey_sessions(train: pl.DataFrame) -> pl.DataFrame:
    """Re-key every track to v2 keys, drop unkeyable ones, dedupe within a session (order kept),
    and drop sessions left empty."""
    cache: dict[str, str | None] = {}
    lists = []
    for tracks in train["tracks"].to_list():
        out: dict[str, None] = {}
        for t in tracks:
            if t not in cache:
                cache[t] = rekey(t)
            if cache[t] is not None:
                out[cache[t]] = None
        lists.append(list(out))
    df = train.with_columns(pl.Series("tracks", lists, dtype=pl.List(pl.String)))
    return df.filter(pl.col("tracks").list.len() > 0)


def _write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _col_normalised(x: sp.csr_matrix) -> sp.csr_matrix:
    norms = np.sqrt(np.asarray(x.sum(axis=0)).ravel())
    return (x @ sp.diags(1 / np.maximum(norms, 1e-9))).tocsr()


def export_artifacts(train: pl.DataFrame, out: Path, als_factors=256, als_alpha=100.0, als_reg=0.01) -> dict:
    from musicrec.models.als import ImplicitALS  # pulls in `implicit`; export only
    from musicrec.models.cooccurrence import CoOccurrence

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    df = rekey_sessions(train)

    cooc = CoOccurrence()
    cooc.fit(df)
    vocab, counts = cooc.vocab, cooc.popular.counts
    _write_json(out / "vocab.json", vocab.tracks)
    sp.save_npz(out / "cooc_xn.npz", cooc.xn_csc.tocsr())
    np.save(out / "popularity.npy", counts.astype(np.int32))

    als = ImplicitALS(factors=als_factors, regularization=als_reg, alpha=als_alpha)
    als.fit(df)
    assert als.vocab.tracks == vocab.tracks
    items = np.asarray(als.model.item_factors, dtype=np.float32)
    assert np.isfinite(items.astype(np.float16)).all()
    np.save(out / "als_items.npy", items.astype(np.float16))
    meta = {"factors": als_factors, "alpha": als_alpha, "regularization": als_reg,
            "iterations": als.params["iterations"], "random_state": als.params["random_state"],
            "items": len(vocab.tracks), "dtype": "float16"}
    _write_json(out / "als_meta.json", meta)

    artists = sorted({artist_of(t) for t in vocab.tracks})
    a_index = {a: i for i, a in enumerate(artists)}
    track_artist = np.array([a_index[artist_of(t)] for t in vocab.tracks])
    to_artist = sp.csr_matrix((np.ones(len(track_artist), np.float32),
                               (np.arange(len(track_artist)), track_artist)),
                              shape=(len(track_artist), len(artists)))
    xa = (vocab.matrix() @ to_artist).tocsr()
    xa.data[:] = 1  # binary: the artist was played in the session
    _write_json(out / "artist_vocab.json", artists)
    sp.save_npz(out / "artist_xn.npz", _col_normalised(xa))

    top: dict[str, list[str]] = {a: [] for a in artists}
    for i in np.lexsort((np.arange(len(counts)), -counts)):
        lst = top[artists[track_artist[i]]]
        if len(lst) < ARTIST_TOP:
            lst.append(vocab.tracks[i])
    _write_json(out / "artist_top.json", top)

    manifest = {
        "files": {f: hashlib.sha256((out / f).read_bytes()).hexdigest() for f in FILES},
        "bytes": sum((out / f).stat().st_size for f in FILES),
        "sessions": df.height,
        "tracks": len(vocab.tracks),
        "artists": len(artists),
        "als": meta,
    }
    _write_json(out / "manifest.json", manifest)
    return manifest


class Models:
    """Serving-side models. Seeds are v2 track keys; unknown seeds are ignored."""

    @classmethod
    def load(cls, d: Path) -> "Models":
        d = Path(d)
        missing = [f for f in FILES if not (d / f).is_file()]
        if missing:
            raise FileNotFoundError(f"missing model artefacts in {d}: {', '.join(missing)}")
        m = cls()
        m.tracks = _read_json(d / "vocab.json")
        m._index = {t: i for i, t in enumerate(m.tracks)}
        m._xn = sp.load_npz(d / "cooc_xn.npz").tocsc()  # same layout as v1 CoOccurrence
        m._xn_t = m._xn.T  # CSR view, no copy
        m._pop = np.load(d / "popularity.npy")
        m._y = np.load(d / "als_items.npy")
        meta = _read_json(d / "als_meta.json")
        m._alpha, m._reg = np.float32(meta["alpha"]), np.float32(meta["regularization"])
        f = m._y.shape[1]
        m._yty = np.zeros((f, f), np.float32)
        for s in range(0, len(m._y), _CHUNK):
            c = m._y[s:s + _CHUNK].astype(np.float32)
            m._yty += c.T @ c
        m.artists = _read_json(d / "artist_vocab.json")
        m._a_index = {a: i for i, a in enumerate(m.artists)}
        m._xa = sp.load_npz(d / "artist_xn.npz").tocsc()
        m._xa_t = m._xa.T
        m.artist_top: dict[str, list[str]] = _read_json(d / "artist_top.json")
        return m

    def knows(self, track: str) -> bool:
        return track in self._index

    def knows_artist(self, artist: str) -> bool:
        return artist in self._a_index

    def rank(self, team: str, seeds: list[str], k: int) -> list[str]:
        """Best k tracks for the seeds, seeds excluded; [] when no seed is known."""
        if team in ("cooc", "cooc_b"):
            return self._cooc(seeds, k)
        if team == "als":
            return self._als(seeds, k)
        raise ValueError(f"unknown team {team!r}")

    def _cooc(self, seeds: list[str], k: int) -> list[str]:
        cols = [self._index[s] for s in seeds if s in self._index]
        if not cols:
            return []
        u = np.asarray(self._xn[:, cols].sum(axis=1)).ravel()
        return top_k(self._xn_t @ u, self.tracks, set(seeds), k)

    def _als_system(self, cols: list[int]) -> tuple[np.ndarray, np.ndarray]:
        # implicit 0.7.3 recalculate_user with binary r: confidence c = alpha on the seeds, and
        # u = (YtY + reg*I + (alpha - 1) * Ys^T Ys)^-1 (alpha * sum of seed rows)
        ys = self._y[cols].astype(np.float32)
        a = self._yty + self._reg * np.eye(len(self._yty), dtype=np.float32) + (self._alpha - 1) * (ys.T @ ys)
        return ys, a

    def _als(self, seeds: list[str], k: int) -> list[str]:
        cols = sorted({self._index[s] for s in seeds if s in self._index})
        if not cols:
            return []
        ys, a = self._als_system(cols)
        u = np.linalg.solve(a, self._alpha * ys.sum(axis=0)).astype(np.float32)
        scores = np.empty(len(self._y), np.float32)
        for s in range(0, len(self._y), _CHUNK):
            scores[s:s + _CHUNK] = self._y[s:s + _CHUNK].astype(np.float32) @ u
        # like implicit, no score threshold; ties by index (= track ID) order as in top_k
        order = np.lexsort((np.arange(len(scores)), -scores))
        exclude, out = set(seeds), []
        for i in order:
            if self.tracks[i] not in exclude:
                out.append(self.tracks[i])
                if len(out) == k:
                    break
        return out

    def top_seed(self, seeds: list[str], track: str, team: str = "cooc") -> str:
        """The seed with the largest term in `team`'s score for `track` (first seed on ties or if nothing is
        known). cooc: the seed's cosine with the track. als: the score y_i . u is linear in the seeds, so seed s
        adds alpha * y_i . A^-1 y_s."""
        known = list(dict.fromkeys(s for s in seeds if s in self._index))
        if not known or track not in self._index:
            return seeds[0]
        cols = [self._index[s] for s in known]
        if team == "als":
            ys, a = self._als_system(sorted(set(cols)))  # the same system _als solves for these seeds
            contrib = self._y[self._index[track]].astype(np.float32) @ np.linalg.solve(a, self._y[cols].astype(np.float32).T)
        else:
            contrib = (self._xn[:, cols].T @ self._xn[:, [self._index[track]]]).toarray().ravel()
        return known[int(np.argmax(contrib))]

    def top_seed_artist(self, known: list[str], artist: str) -> str:
        """The seed artist most co-listened with `artist` (first one on ties or if nothing is known)."""
        ok = [a for a in known if a in self._a_index]
        if not ok or artist not in self._a_index:
            return known[0]
        cols = [self._a_index[a] for a in ok]
        contrib = (self._xa[:, cols].T @ self._xa[:, [self._a_index[artist]]]).toarray().ravel()
        return ok[int(np.argmax(contrib))]

    def artist_rank(self, artists: list[str], k: int) -> list[str]:
        """Artists most co-listened with the given ones (cosine over sessions), inputs excluded."""
        cols = [self._a_index[a] for a in artists if a in self._a_index]
        if not cols:
            return []
        u = np.asarray(self._xa[:, cols].sum(axis=1)).ravel()
        return top_k(self._xa_t @ u, self.artists, set(artists), k)

    def popular(self, exclude: set[str], k: int) -> list[str]:
        return top_k(self._pop, self.tracks, exclude, k)
