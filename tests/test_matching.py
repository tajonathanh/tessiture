from musicrec.app.matching import Matcher, rekey, track_key_v2
from musicrec.data.listenbrainz import track_key


def test_slash_variant_title():
    assert track_key_v2("Radiohead", "Weird Fishes / Arpeggi") == track_key_v2("Radiohead", "Weird Fishes")


def test_en_and_em_dash_cut_like_hyphen():
    assert track_key_v2("A", "Song – Remastered 2011") == track_key_v2("A", "Song - Remastered") == "a\tsong"
    assert track_key_v2("A", "Song — Live") == "a\tsong"


def test_unclosed_bracket_dropped():
    assert track_key_v2("A", "Song (feat. B") == "a\tsong"


def test_accents_stripped():
    assert track_key_v2("Beyoncé", "Déjà Vu") == "beyonce\tdeja vu"


def test_multi_artist_keeps_first():
    for a in ["Calvin Harris, Dua Lipa", "Calvin Harris & Dua Lipa", "Calvin Harris x Dua Lipa", "Calvin Harris and Dua Lipa"]:
        assert track_key_v2(a, "One Kiss") == "calvin harris\tone kiss"


def test_acdc_slash_in_artist_kept():
    assert track_key_v2("AC/DC", "Thunderstruck") == "ac/dc\tthunderstruck"


def test_rekey_matches_direct_v2():
    for a, t in [("Beyoncé", "Déjà Vu (Live)"), ("Radiohead", "Weird Fishes / Arpeggi"), ("Calvin Harris, Dua Lipa", "One Kiss")]:
        assert rekey(track_key(a, t)) == track_key_v2(a, t)


def test_matcher_exact_then_fuzzy_same_artist():
    m = Matcher(["radiohead\tweird fishes", "radiohead\tnude", "muse\tuprising"])
    assert m.match("Radiohead", "Weird Fishes/Arpeggi") == "radiohead\tweird fishes"
    assert m.match("Radiohead", "Weird Fishez") == "radiohead\tweird fishes"   # ratio >= 0.85
    assert m.match("Radiohead", "Creep") is None                                # below threshold
    assert m.match("Muse", "Weird Fishes") is None                              # never across artists
    assert m.knows_artist("RADIOHEAD") and not m.knows_artist("Coldplay")


def test_fuzzy_tie_breaks_alphabetically_regardless_of_order():
    # "some long song a" and "some long song b" are equally similar to "song c"
    for cat in (["x\tsome long song b", "x\tsome long song a"], ["x\tsome long song a", "x\tsome long song b"]):
        assert Matcher(cat).match("X", "Some Long Song C") == "x\tsome long song a"


def _brute(titles, t):
    from difflib import SequenceMatcher
    best, ratio = None, -1.0
    for c in sorted(titles):
        r = SequenceMatcher(None, t, c).ratio()
        if r > ratio:
            best, ratio = c, r
    return best if ratio >= 0.85 else None


def test_fuzzy_match_same_answer_as_full_scan():
    import random
    rng = random.Random(0)
    words = ["love", "night", "fire", "rain", "blue", "heart", "city", "dream", "gold", "run"]
    titles = {" ".join(rng.choices(words, k=rng.randint(1, 4))) for _ in range(300)}
    m = Matcher(f"a\t{t}" for t in titles)
    for _ in range(300):
        q = " ".join(rng.choices(words, k=rng.randint(1, 4))) + rng.choice(["", "s", " x", "e"])
        want = _brute(titles, q)
        assert m.match("A", q) == (None if want is None else f"a\t{want}")


def test_fuzzy_misses_on_a_big_artist_stay_fast():
    # 400 titles for one artist (the real catalogue's biggest has 323), 200 unknown seeds: the full scan took
    # ~9 s on the real catalogue and blocked the only worker
    import random
    import time
    rng = random.Random(1)
    words = ["love", "night", "fire", "rain", "blue", "heart", "city", "dream", "gold", "run", "ghost", "summer",
             "baby", "killer", "money", "angel", "devil", "ocean", "paradise", "smoke"]
    m = Matcher(f"a\t{' '.join(rng.choices(words, k=rng.randint(1, 5)))}" for _ in range(400))
    t0 = time.perf_counter()
    for i in range(200):
        m.match("A", f"unreleased demo {i} (remix version)")
    assert time.perf_counter() - t0 < 1.0


def test_repeated_lookups_are_cached():
    m = Matcher(["a\tsong"])
    m.match("A", "Songs")
    m.match("A", "Songs")
    assert m.match.cache_info().hits == 1
