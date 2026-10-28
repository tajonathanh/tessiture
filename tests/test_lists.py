import random

from musicrec.app.lists import BANNER_POPULAR, BuiltList, Slot, build_list, team_draft

TRACKS = [f"art{i % 10}\ttitle{i}" for i in range(100)]
RA = [f"ra{i}" for i in range(40)]
RB = [f"rb{i}" for i in range(40)]
SEEDS = ["sa	song one", "sb	song two"]
SEEDS1 = ["sa	song one"]


class FakeModels:
    """Fixed rankings, no artefacts. Mirrors the real Models API."""

    def __init__(self, rank_len=200, known_artists=("art1", "art2"), known_tracks=()):
        self.tracks = TRACKS
        self.rank_len = rank_len
        self.known_artists = list(known_artists)
        self.known_tracks = set(known_tracks)
        self.artist_top = {"art1": [t for t in TRACKS if t.startswith("art1\t")],
                           "art2": [t for t in TRACKS if t.startswith("art2\t")],
                           "art3": [t for t in TRACKS if t.startswith("art3\t")]}

    def knows(self, track):
        return track in self.known_tracks

    def knows_artist(self, artist):
        return artist in self.known_artists

    def rank(self, team, seeds, k):
        base = TRACKS[:50] if team == "als" else TRACKS[40:90]
        return [t for t in base if t not in seeds][: min(k, self.rank_len)]

    def top_seed(self, seeds, track, team="cooc"):
        return seeds[0] if team == "als" else seeds[-1]

    def top_seed_artist(self, known, artist):
        return known[-1]

    def artist_rank(self, artists, k):
        return [a for a in ["art3"] if a not in artists][:k]

    def popular(self, exclude, k):
        return [t for t in reversed(TRACKS) if t not in exclude][:k]


def _a_first_share(rng_factory, runs=10_000):
    firsts = []
    for i in range(runs):
        out = team_draft(RA, RB, 18, rng_factory(i), set())
        firsts += [t == "A" for _, t, first in out if first]
    return sum(firsts) / len(firsts)


def test_team_draft_fair_over_many_flips():
    share = _a_first_share(random.Random)
    assert abs(share - 0.5) < 0.02


def test_team_draft_coin_check_can_fail():
    class Biased(random.Random):
        def random(self):
            return 0.1

    share = _a_first_share(Biased, runs=100)
    assert share > 0.9 or share < 0.1


def test_team_draft_skips_duplicates_and_excluded():
    out = team_draft(["x", "y", "z"], ["y", "x", "w"], 4, random.Random(1), {"z"})
    tracks = [t for t, _, _ in out]
    assert len(tracks) == len(set(tracks)) and "z" not in tracks


def test_team_first_recorded():
    out = team_draft(RA, RB, 18, random.Random(3), set())
    for r in range(9):
        first, second = out[2 * r], out[2 * r + 1]
        assert first[2] is True and second[2] is False
        assert first[1] != second[1]


def test_list_has_20_unique_slots_2_random_no_seeds():
    b = build_list(SEEDS, [], FakeModels(), ("cooc", "als"), random.Random(0))
    assert isinstance(b, BuiltList) and b.path == "model"
    assert isinstance(b.slots[0], Slot)
    assert [s.position for s in b.slots] == list(range(20))
    tracks = [s.track for s in b.slots]
    assert len(tracks) == 20 and len(set(tracks)) == 20
    assert not set(SEEDS) & set(tracks)
    assert sum(s.source == "random" for s in b.slots) == 2
    assert all(s.team is None and s.team_first is None for s in b.slots if s.source == "random")
    assert sum(s.team == "A" for s in b.slots) == 9 and sum(s.team == "B" for s in b.slots) == 9


def test_deterministic_for_seeded_rng():
    a = build_list(SEEDS1, [], FakeModels(), ("cooc", "als"), random.Random(5))
    b = build_list(SEEDS1, [], FakeModels(), ("cooc", "als"), random.Random(5))
    assert a == b


def test_candidate_exhaustion_pads_with_popular_under_team_label():
    b = build_list(SEEDS1, [], FakeModels(rank_len=3), ("cooc", "als"), random.Random(0))
    assert len(b.slots) == 20 and len({s.track for s in b.slots}) == 20
    assert {s.team for s in b.slots if s.source != "random"} == {"A", "B"}
    padded = [s for s in b.slots if s.source != "random" and s.reason == "Popular with listeners right now"]
    assert padded and {s.source for s in padded} <= {"cooc", "als"}


def test_aa_phase_uses_cooc_b_label():
    b = build_list(SEEDS1, [], FakeModels(), ("cooc", "cooc_b"), random.Random(2))
    assert {s.source for s in b.slots if s.team} == {"cooc", "cooc_b"}
    assert {s.source for s in b.slots if s.team == "B"} == {"cooc_b"}
    for s in b.slots:
        if s.team == "A":
            assert s.reason in ("Because you added song one", "Popular with listeners right now")
        if s.team == "B":
            assert s.reason in ("Because you added song one", "Popular with listeners right now")


def test_artist_fallback_when_no_track_matched():
    b = build_list([], ["unknown", "art2", "art1"], FakeModels(), ("cooc", "als"), random.Random(0))
    assert b.path == "artist_fallback"
    assert len(b.slots) == 20 and len({s.track for s in b.slots}) == 20
    assert sum(s.source == "random" for s in b.slots) == 2
    non_random = [s for s in b.slots if s.source != "random"]
    assert all(s.source == "artist_fallback" and s.team is None and s.team_first is None for s in non_random)
    # related artists' tracks name the seed artist they came from; seed artists' own tracks say "More from"
    for s in non_random:
        artist = s.track.partition("\t")[0]
        if artist in ("art1", "art2"):
            assert s.reason == f"More from {artist}"
        else:
            assert s.reason == "Because you added art1"
    assert any(s.track.startswith("art3\t") for s in non_random)


def test_popular_when_nothing_matched():
    b = build_list([], ["nobody"], FakeModels(), ("cooc", "als"), random.Random(0))
    assert b.path == "popular"
    assert len(b.slots) == 20 and len({s.track for s in b.slots}) == 20
    non_random = [s for s in b.slots if s.source != "random"]
    assert len(non_random) == 18
    assert all(s.source == "popular" and s.team is None and s.reason == "Popular with listeners right now"
               for s in non_random)
    assert "here's what's popular" in BANNER_POPULAR


def test_reasons_exact_copy():
    # both teams use one template, each naming the seed that contributed most in its own model, so the
    # reason line neither reveals the team nor gives one model a more convincing explanation
    b = build_list(SEEDS, [], FakeModels(), ("cooc", "als"), random.Random(0))
    assert BANNER_POPULAR == "We don't know these songs yet — here's what's popular"
    for s in b.slots:
        if s.source == "random":
            assert s.reason == "Wildcard — picked at random"
        elif s.source == "als":
            assert s.reason == "Because you added song one"
        else:
            assert s.source == "cooc"
            assert s.reason == "Because you added song two"
    assert {s.source for s in b.slots} >= {"cooc", "als"}
