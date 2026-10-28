"""Builds one list of picks: team-draft interleaving of two models plus random slots, with a cold-start ladder."""

import random
from dataclasses import dataclass

BANNER_POPULAR = "We don't know these songs yet — here's what's popular"
# One template for both teams, naming the seed with the largest term in the picking model's own score: the line is
# true for either model and does not tell the user (or tilt their click) which team picked the card.
REASON_BECAUSE = "Because you added {name}"
REASON_MORE = "More from {name}"
REASON_POPULAR = "Popular with listeners right now"
REASON_RANDOM = "Wildcard — picked at random"
_RANK_K = 200


@dataclass
class Slot:
    position: int
    track: str
    source: str
    team: str | None
    team_first: bool | None
    reason: str


@dataclass
class BuiltList:
    path: str
    slots: list[Slot]


def team_draft(rank_a: list[str], rank_b: list[str], n: int, rng: random.Random,
               exclude: set[str]) -> list[tuple[str, str, bool]]:
    """Each round a fair coin picks who goes first; each team takes its best track not yet taken."""
    ranks = {"A": rank_a, "B": rank_b}
    ptr = {"A": 0, "B": 0}
    taken = set(exclude)
    out: list[tuple[str, str, bool]] = []
    while len(out) < n:
        order = ("A", "B") if rng.random() < 0.5 else ("B", "A")
        progressed = False
        for i, team in enumerate(order):
            if len(out) >= n:
                break
            r = ranks[team]
            while ptr[team] < len(r) and r[ptr[team]] in taken:
                ptr[team] += 1
            if ptr[team] < len(r):
                track = r[ptr[team]]
                taken.add(track)
                out.append((track, team, i == 0))
                progressed = True
        if not progressed:
            break
    return out


def _title(key: str) -> str:
    return key.partition("\t")[2]


def _random_tracks(models, taken: set[str], k: int, rng: random.Random) -> list[str]:
    out: list[str] = []
    taken = set(taken)
    for _ in range(k):
        pick = None
        for _ in range(200):
            c = rng.choice(models.tracks)
            if c not in taken:
                pick = c
                break
        if pick is None:  # tiny catalogue: deterministic scan
            pick = next((t for t in models.tracks if t not in taken), None)
        if pick is None:
            break
        taken.add(pick)
        out.append(pick)
    return out


def _fallback_picks(known: list[str], models, k: int) -> list[tuple[str, str]]:
    """(track, reason) pairs: related artists' top tracks, then the seed artists' own, then popular."""
    related = [a for a in models.artist_rank(known, 50) if a in models.artist_top]
    because = {a: REASON_BECAUSE.format(name=models.top_seed_artist(known, a)) for a in related}
    picks: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(track: str, why: str) -> None:
        if track not in seen:
            seen.add(track)
            picks.append((track, why))

    # round-robin over related artists so one artist does not fill the list
    for depth in range(max(len(models.artist_top[a]) for a in related) if related else 0):
        for a in related:
            if depth < len(models.artist_top[a]):
                add(models.artist_top[a][depth], because[a])
    for depth in range(max((len(models.artist_top.get(a, [])) for a in known), default=0)):
        for a in known:
            top = models.artist_top.get(a, [])
            if depth < len(top):
                add(top[depth], REASON_MORE.format(name=a))
    picks = picks[:k]
    if len(picks) < k:
        for t in models.popular(seen, k - len(picks)):
            picks.append((t, REASON_POPULAR))
    return picks


def build_list(matched: list[str], seed_artists: list[str], models, teams: tuple[str, str],
               rng: random.Random, n: int = 20, n_random: int = 2) -> BuiltList:
    n_pick = n - n_random
    seeds = set(matched)
    slots_in: list[tuple[str, str, str | None, bool | None, str]] = []  # track, source, team, first, reason

    if matched:
        path = "model"
        ranks, own = [], []
        for team in teams:
            r = models.rank(team, matched, _RANK_K)
            ranks.append(r + models.popular(seeds | set(r), _RANK_K))  # exhaustion: pad, same team label
            own.append(set(r))
        for track, t, first in team_draft(ranks[0], ranks[1], n_pick, rng, seeds):
            i = 0 if t == "A" else 1
            name = teams[i]
            if track not in own[i]:
                reason = REASON_POPULAR
            else:
                reason = REASON_BECAUSE.format(name=_title(models.top_seed(matched, track, name)))
            slots_in.append((track, name, t, first, reason))
    else:
        known = [a for a in seed_artists if models.knows_artist(a)]
        if known:
            path = "artist_fallback"
            for track, reason in _fallback_picks(known, models, n_pick):
                slots_in.append((track, "artist_fallback", None, None, reason))
        else:
            path = "popular"
            for track in models.popular(seeds, n_pick):
                slots_in.append((track, "popular", None, None, REASON_POPULAR))

    taken = seeds | {s[0] for s in slots_in}
    randoms = _random_tracks(models, taken, n_random, rng)
    total = len(slots_in) + len(randoms)
    rand_pos = sorted(rng.sample(range(total), len(randoms)))
    slots: list[Slot] = []
    picks, rnd = iter(slots_in), iter(randoms)
    for pos in range(total):
        if pos in rand_pos:
            slots.append(Slot(pos, next(rnd), "random", None, None, REASON_RANDOM))
        else:
            track, source, team, first, reason = next(picks)
            slots.append(Slot(pos, track, source, team, first, reason))
    return BuiltList(path, slots)
