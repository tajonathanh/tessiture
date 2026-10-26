"""Static checks on the page files (Apple terms, privacy notice, no preview URLs in storage, CSP-safe markup)."""

import re
from pathlib import Path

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
    for needle in ("12", "CNIL", "Frankfurt", "{{CONTACT_EMAIL}}"):
        assert needle in p, needle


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
