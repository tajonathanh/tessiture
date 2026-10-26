from dataclasses import dataclass

import numpy as np
import polars as pl
import scipy.sparse as sp


@dataclass
class Vocab:
    """Track IDs in sorted order (so index order == ID order, which gives stable tie-breaks)."""

    tracks: list[str]
    index: dict[str, int]
    _rows: np.ndarray
    _cols: np.ndarray
    _n_sessions: int

    @classmethod
    def from_sessions(cls, sessions: pl.DataFrame) -> "Vocab":
        long = sessions.select(pl.col("tracks")).with_row_index("row").explode("tracks")
        tracks = long["tracks"].unique().sort().to_list()
        ids = pl.DataFrame({"tracks": tracks}).with_row_index("col")
        long = long.join(ids, on="tracks", how="left")
        return cls(
            tracks=tracks,
            index={t: i for i, t in enumerate(tracks)},
            _rows=long["row"].to_numpy(),
            _cols=long["col"].to_numpy(),
            _n_sessions=sessions.height,
        )

    def matrix(self) -> sp.csr_matrix:
        """Binary sessions x tracks matrix."""
        data = np.ones(len(self._rows), dtype=np.float32)
        return sp.csr_matrix((data, (self._rows, self._cols)), shape=(self._n_sessions, len(self.tracks)))
