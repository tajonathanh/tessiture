"""Turn a playlist from any service (file, pasted text, Deezer link) into (artist, title) pairs."""
from __future__ import annotations

import csv
import io
import re

import requests

MAX_BYTES = 1_000_000
MAX_LINES = 2000
MAX_SEEDS = 200

ARTIST_KEYS = {"artist", "artist name", "artists", "artiste"}
TITLE_KEYS = {"title", "name", "track", "track name", "song", "titre"}
_DEEZER_RE = re.compile(r"^https?://(www\.)?deezer\.com/([a-z]{2}/)?playlist/(\d+)")
_DASH_RE = re.compile(r"\s+[-–—]\s+")


class ImportFormatError(Exception):
    def __init__(self, message: str, format_tried: str = "", bad_lines: list[str] | None = None):
        super().__init__(message)
        self.format_tried = format_tried
        self.bad_lines = (bad_lines or [])[:3]


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _parse_table(lines: list[str]) -> list[tuple[str, str]] | None:
    header = lines[0]
    sep = max("\t;,", key=header.count)
    if header.count(sep) == 0:
        return None
    rows = list(csv.reader(lines, delimiter=sep))
    names = [c.strip().lower() for c in rows[0]]
    a = next((i for i, n in enumerate(names) if n in ARTIST_KEYS), None)
    t = next((i for i, n in enumerate(names) if n in TITLE_KEYS), None)
    if a is None or t is None:
        return None
    out = []
    for r in rows[1:]:
        if len(r) > max(a, t) and r[a].strip() and r[t].strip():
            out.append((r[a].strip(), r[t].strip()))
    return out


def parse_playlist(data: bytes) -> list[tuple[str, str]]:
    if len(data) > MAX_BYTES:
        raise ImportFormatError("File too large", "size")
    lines = [ln.strip() for ln in _decode(data).splitlines() if ln.strip()]
    if len(lines) > MAX_LINES:
        raise ImportFormatError(f"Too many lines (max {MAX_LINES})", "size")
    if not lines:
        raise ImportFormatError("Empty input", "empty")
    table = _parse_table(lines)
    if table:
        return table
    pairs, bad = [], []
    for ln in lines:
        parts = _DASH_RE.split(ln, maxsplit=1)
        if len(parts) == 2 and parts[0] and parts[1]:
            pairs.append((parts[0].strip(), parts[1].strip()))
        else:
            bad.append(ln)
    if not pairs:
        raise ImportFormatError("Could not read any 'Artist - Title' line", "lines", bad)
    return pairs


def deezer_playlist_id(url: str) -> int:
    m = _DEEZER_RE.match(url.strip())
    if not m:
        raise ImportFormatError("Not a Deezer playlist link", "deezer", [url.strip()])
    return int(m.group(3))


def fetch_deezer(playlist_id: int, http=requests) -> list[tuple[str, str]]:
    url = f"https://api.deezer.com/playlist/{playlist_id}/tracks"
    out: list[tuple[str, str]] = []
    while url and len(out) < MAX_LINES:
        resp = http.get(url, timeout=10)
        resp.raise_for_status()
        body = resp.json()
        for tr in body.get("data", []):
            out.append((tr["artist"]["name"], tr["title"]))
        url = body.get("next")
        if url and not url.startswith("https://api.deezer.com/"):
            break
    return out[:MAX_LINES]
