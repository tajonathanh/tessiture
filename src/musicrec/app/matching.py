"""v2 track matching: a more forgiving key than v1's, plus a fuzzy catalogue matcher."""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from functools import lru_cache
from difflib import SequenceMatcher

from musicrec.data.listenbrainz import track_key

FUZZY_THRESHOLD = 0.85

_ARTIST_SPLIT = re.compile(r",\s|\s&\s|\sx\s|\sand\s")
_UNCLOSED = re.compile(r"[\(\[][^\)\]]*$")


def _fold(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).casefold()


def track_key_v2(artist: str | None, title: str | None) -> str | None:
    a = _ARTIST_SPLIT.split(_fold(artist), maxsplit=1)[0]
    t = _fold(title).replace(" – ", " - ").replace(" — ", " - ")
    t = t.split("/")[0]  # also catches "A/B" without spaces
    t = _UNCLOSED.sub("", t)
    return track_key(a, t)


def rekey(v1_key: str) -> str | None:
    artist, _, title = v1_key.partition("\t")
    return track_key_v2(artist, title)


def artist_of(key: str) -> str:
    return key.split("\t", 1)[0]


class Matcher:
    def __init__(self, catalogue: Iterable[str]):
        self._keys = set(catalogue)
        self._titles: dict[str, list[str]] = defaultdict(list)
        for k in sorted(self._keys):
            self._titles[artist_of(k)].append(k.split("\t", 1)[1])

        # import and recommend look up the same songs; the catalogue never changes while the app runs
        self.match = lru_cache(maxsize=50_000)(self._match)

    def _match(self, artist: str | None, title: str | None) -> str | None:
        key = track_key_v2(artist, title)
        if key is None:
            return None
        if key in self._keys:
            return key
        a, t = key.split("\t", 1)
        best, best_ratio = None, -1.0
        sm = SequenceMatcher(None, b=t)  # b is indexed once; same picks as a[t]/b[cand] on 3000 real titles
        for cand in self._titles.get(a, ()):  # sorted, so on a tie the first (smallest) title stays
            sm.set_seq1(cand)
            # real_quick_ratio and quick_ratio are cheap upper bounds of ratio: skip titles that can't win
            floor = max(FUZZY_THRESHOLD, best_ratio)
            if sm.real_quick_ratio() < floor or sm.quick_ratio() < floor:
                continue
            r = sm.ratio()
            if r > best_ratio:
                best, best_ratio = cand, r
        return f"{a}\t{best}" if best is not None and best_ratio >= FUZZY_THRESHOLD else None

    def knows_artist(self, artist: str) -> bool:
        key = track_key_v2(artist, "x")
        return key is not None and artist_of(key) in self._titles
