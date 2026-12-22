"""Static checks on the page files (Apple terms, privacy notice, no preview URLs in storage, CSP-safe markup)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "src" / "musicrec" / "app" / "static"


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_index_has_itunes_footer():
    assert "Previews provided courtesy of iTunes" in _read("index.html")


def test_app_js_never_stores_preview_url():
    js = _read("app.js")
    for line in js.splitlines():
        if "localStorage" in line or "store.set(" in line:  # store.* wraps localStorage
            assert "preview" not in line.lower(), line
    # metadata (with previewUrl) lives in an in-memory Map only
    assert "previewUrl" in js


def test_privacy_page_content():
    p = _read("privacy.html")
    for needle in ("12", "CNIL", "Frankfurt", "{{CONTACT_EMAIL}}", "{{OPERATOR_NAME}}"):
        assert needle in p, needle
    # Render's edge network sees every visitor's IP address, so the notice names it (DPIA action 2)
    assert p.count("Cloudflare") >= 2  # English and French


def test_brand_name_and_logo():
    import xml.etree.ElementTree as ET

    ET.fromstring(_read("logo.svg"))  # well-formed, served from 'self' so the CSP allows it
    for name in ("index.html", "privacy.html"):
        page = _read(name)
        assert "which one?" in page and "Music picks" not in page, name
        assert '<link rel="icon" href="/static/logo.svg"' in page, name
        assert 'src="/static/logo.svg"' in page, name


def test_privacy_language_switch():
    # One language at a time via :target (the CSP allows no inline script); each link flips to the other one
    page, css = _read("privacy.html"), _read("app.css")
    assert '<body class="lang-page">' in page
    assert 'href="#fr" lang="fr" class="to-fr"' in page and 'href="#en" lang="en" class="to-en"' in page
    assert "@supports selector(:has(a))" in css  # without :has, both languages stay visible, never neither
    assert ".lang-page:has(#fr:target) #en" in css
    assert ".lang-page article { scroll-margin-top: 80px; }" in css  # live 2026-10-27: title landed under the bar


def test_no_inline_scripts_or_styles():
    for name in ("index.html", "privacy.html"):
        page = _read(name)
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", page), name
        assert "<style" not in page and " style=" not in page, name
        assert not re.search(r"\son[a-z]+=", page), name


def test_app_js_never_uses_innerhtml_or_sendbeacon():
    js = _read("app.js")
    assert "innerHTML" not in js
    assert "sendBeacon" not in js


def test_consent_is_versioned_and_decline_tells_server():
    js = _read("app.js")
    assert "/api/status" in js and "/api/decline" in js
    assert '"agreed:"' in js and '"declined:"' in js


def test_progress_reported_before_flush_on_leave():
    js = _read("app.js")
    assert re.search(r'visibilitychange".*?reportProgress\(\);\s*flush\(\)', js, re.S)
    assert re.search(r'"pagehide".*?reportProgress\(\);\s*flush\(\)', js, re.S)


def _matcher_js() -> str:
    m = re.search(r"// <itunes-match>(.*?)// </itunes-match>", _read("app.js"), re.S)
    assert m, "matcher block markers missing"
    return m.group(1)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_itunes_result_must_be_same_artist_and_title():
    cases = {
        # slot artist, iTunes results -> expected index of accepted result (or null)
        "plain": (["radiohead", "let down"], [{"artistName": "Radiohead", "trackName": "Let Down"}], 0),
        "accents": (["beyonce", "halo"], [{"artistName": "Beyoncé", "trackName": "Halo"}], 0),
        "skips wrong artist": (["daft punk", "one more time"],
                               [{"artistName": "Some Cover Band", "trackName": "One More Time"},
                                {"artistName": "Daft Punk", "trackName": "One More Time"}], 1),
        "feat": (["stromae", "alors on danse"], [{"artistName": "Stromae feat. Kanye West", "trackName": "Alors on danse"}], 0),
        "first of several": (["simon", "the boxer"], [{"artistName": "Simon & Garfunkel", "trackName": "The Boxer"}], 0),
        "comma list": (["drake", "x"], [{"artistName": "Drake, Future", "trackName": "x"}], 0),
        "x collab": (["calvin harris", "y"], [{"artistName": "Calvin Harris x Dua Lipa", "trackName": "y"}], 0),
        "none": (["radiohead", "creep"], [{"artistName": "Scala & Kolacny Brothers", "trackName": "Creep"}], None),
        "empty": (["radiohead", "creep"], [], None),
        "title punctuation": (["daft punk", "harder, better, faster, stronger"],
                              [{"artistName": "Daft Punk", "trackName": "Around the World"},
                               {"artistName": "Daft Punk", "trackName": "Harder Better Faster Stronger"}], 1),
        "artist only is not enough": (["radiohead", "creep"], [{"artistName": "Radiohead", "trackName": "Karma Police"}], None),
        "slash suffix": (["daft punk", "one more time"],
                         [{"artistName": "Daft Punk", "trackName": "One More Time / Aerodynamic"}], 0),
        "dash suffix": (["daft punk", "harder better faster stronger"],
                        [{"artistName": "Daft Punk", "trackName": "Harder, Better, Faster, Stronger - Alive 2007"}], 0),
        "slot title longer": (["modjo", "lady (hear me tonight) - radio edit"],
                              [{"artistName": "Modjo", "trackName": "Lady"}], 0),
        "prefix needs a word break": (["abba", "a"], [{"artistName": "ABBA", "trackName": "Angel Eyes"}], None),
        "prefers same title": (["radiohead", "creep"], [{"artistName": "Radiohead", "trackName": "Karma Police"},
                                                        {"artistName": "Radiohead", "trackName": "Creep (Acoustic)"}], 1),
    }
    script = _matcher_js() + "\nconst cases = " + json.dumps(cases) + """;
const out = {};
for (const [name, [[artist, title], results, want]] of Object.entries(cases)) {
  const got = pickResult({artist, title}, results);
  out[name] = got === null ? null : results.indexOf(got);
}
console.log(JSON.stringify(out));"""
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    got = json.loads(res.stdout)
    assert got == {k: v[2] for k, v in cases.items()}


def _function_body(js: str, name: str) -> str:
    start = js.index(f"function {name}(")
    depth, i = 0, js.index("{", start)
    for j in range(i, len(js)):
        depth += {"{": 1, "}": -1}.get(js[j], 0)
        if depth == 0:
            return js[i:j + 1]
    raise AssertionError(f"unbalanced {name}")


def test_every_card_starts_unsaved():
    # a pick saved in an earlier list must not show as saved (and so can't earn its team a save) in a later one
    body = _function_body(_read("app.js"), "buildCard")
    assert 'saveBtn.setAttribute("aria-pressed", "false")' in body
    assert "savedList(" not in body and "K_SAVED" not in body


def test_apple_links_use_the_official_badge_artwork():
    # Apple: "never create your own Apple Music badge" — both link sites use the downloaded SVG, unmodified
    js = _read("app.js")
    assert js.count("appleBadge(") >= 3  # the helper plus the card and Saved-list call sites
    assert '"/static/apple-music-badge.svg"' in js and 'alt = "Listen on Apple Music"' in js
    assert 'el("span", null, "Listen on Apple Music")' not in js
    assert (STATIC / "apple-music-badge.svg").read_bytes() == (STATIC.parents[3] / "docs" / "apple-music-badge.svg").read_bytes()


# --- EN/FR interface -----------------------------------------------------------------------------

def _strings() -> dict:
    """static/i18n.js is `window.I18N = <JSON>;` so the test can read it without a JS engine."""
    src = _read("i18n.js")
    body = src[src.index("window.I18N = ") + len("window.I18N = "):src.rindex(";")]
    return json.loads(body)


def test_i18n_has_the_same_keys_in_both_languages():
    s = _strings()
    assert set(s) == {"en", "fr"}
    for group in ("ui", "server", "reasons"):
        assert set(s["en"][group]) == set(s["fr"][group]), group
        assert all(v.strip() for v in s["fr"][group].values()), group


def test_every_key_the_page_and_script_use_exists():
    ui = _strings()["en"]["ui"]
    page, js = _read("index.html"), _read("app.js")
    used = set(re.findall(r'data-i18n(?:-placeholder|-aria-label)?="([^"]+)"', page))
    used |= set(re.findall(r'\bt\("([^"]+)"', js))
    used |= {k + suffix for k in re.findall(r'\btn\("([^"]+)"', js) for suffix in (".one", ".other")}
    assert used, "nothing translated?"
    assert sorted(used - set(ui)) == []


def test_every_server_message_has_a_translation():
    from musicrec.app import importers, lists, server

    server_msgs = set(_strings()["en"]["server"])
    src = Path(server.__file__).read_text(encoding="utf-8") + Path(importers.__file__).read_text(encoding="utf-8")
    sent = set(re.findall(r'_err\(\d+, "([^"]+)"', src)) | set(re.findall(r'ImportFormatError\("([^"]+)"', src))
    sent |= {server.TOO_MANY, f"Too many lines (max {importers.MAX_LINES})", "Can't read this playlist — is it public?"}
    assert sorted(sent - server_msgs) == []
    reasons = set(_strings()["en"]["reasons"])
    assert {lists.BANNER_POPULAR, lists.REASON_POPULAR, lists.REASON_RANDOM, lists.REASON_BECAUSE, lists.REASON_MORE} <= reasons


def test_language_switch_and_country_label_in_the_top_bar():
    page = _read("index.html")
    assert 'id="lang-btn"' in page
    assert page.index('src="/static/i18n.js"') < page.index('src="/static/app.js"')  # strings load first
    assert 'class="sf-label"' in page  # the country box says what it is: Apple Music, not a language


def test_pages_have_a_meta_description():
    for page in ("index.html", "privacy.html"):
        m = re.search(r'<meta name="description" content="([^"]+)">', _read(page))
        assert m and 50 <= len(m.group(1)) <= 160, page


def test_fonts_and_images_in_the_stylesheet_are_self_hosted_and_licensed():
    css = _read("app.css")
    urls = re.findall(r'url\("?([^")]+)"?\)', css)
    assert urls and all(u.startswith("/static/") for u in urls), urls  # the CSP allows 'self' only
    static = Path(__file__).parents[1] / "src" / "musicrec" / "app" / "static"
    for u in urls:
        assert (static / u.removeprefix("/static/")).is_file(), u
    fonts = sorted((static / "fonts").glob("*.woff2"))
    assert len(fonts) == 2
    assert len(list((static / "fonts").glob("OFL-*.txt"))) == len(fonts)  # SIL OFL: licence ships with the font


def test_french_privacy_notice_names_the_buttons_as_the_french_page_does():
    page, ui = _read("privacy.html"), _strings()["fr"]["ui"]
    french = page[page.index('<article lang="fr"'):]
    for key in ("consent.agree", "consent.decline", "consent.delete", "saved.btn", "delete.btn"):
        assert ui[key] in french, key
    assert "Agree and continue" not in french and "Delete my data" not in french


def test_listening_time_is_reported_before_a_new_list_replaces_the_old_one():
    # the audio "pause" event fires after `playing` and `current` are replaced, so the seconds heard were lost
    body = _function_body(_read("app.js"), "showPicks")
    assert body.index("reportProgress()") < body.index("playing = null") < body.index("current = {")


def test_leaving_the_picks_screen_stops_the_preview():
    assert 'if (name !== "picks") audio.pause();' in _function_body(_read("app.js"), "show")
