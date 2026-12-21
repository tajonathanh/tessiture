"""Turn a playlist from any service (file, pasted text, Deezer link) into (artist, title) pairs."""
from __future__ import annotations

import csv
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


def _parse_table(lines: list[str]):
    """Return None if the header has no separator, else (pairs, skipped, columns).

    pairs is None when no artist/title columns were found.
    """
    header = lines[0]
    sep = max("	;,", key=header.count)
    if header.count(sep) == 0:
        return None
    rows = list(csv.reader(lines, delimiter=sep))
    columns = [c.strip() for c in rows[0]]
    names = [c.lower() for c in columns]
    a = next((i for i, n in enumerate(names) if n in ARTIST_KEYS), None)
    t = next((i for i, n in enumerate(names) if n in TITLE_KEYS), None)
    if a is None or t is None:
        return None, [], columns
    out, skipped = [], []
    for raw, r in zip(lines[1:], rows[1:]):
        if len(r) > max(a, t) and r[a].strip() and r[t].strip():
            out.append((r[a].strip(), r[t].strip()))
        else:
            skipped.append(raw)
    return out, skipped, columns


def parse_playlist_detailed(data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (pairs, skipped raw lines)."""
    if len(data) > MAX_BYTES:
        raise ImportFormatError("File too large", "size")
    lines = [ln.strip() for ln in _decode(data).splitlines() if ln.strip()]
    if len(lines) > MAX_LINES:
        raise ImportFormatError(f"Too many lines (max {MAX_LINES})", "size")
    if not lines:
        raise ImportFormatError("Empty input", "empty")
    table = _parse_table(lines)
    columns: list[str] | None = None
    header_line = None
    if table is not None:
        pairs, skipped, columns = table
        if pairs:
            return pairs, skipped
        header_line = lines[0]
    pairs, bad = [], []
    for ln in lines:
        parts = _DASH_RE.split(ln, maxsplit=1)
        if len(parts) == 2 and parts[0] and parts[1]:
            pairs.append((parts[0].strip(), parts[1].strip()))
        else:
            bad.append(ln)
    if pairs:
        return pairs, bad
    if columns is not None:
        bad = [b for i, b in enumerate(bad) if not (i == 0 and b == header_line)]
        raise ImportFormatError(
            f"Tried a table (columns found: {', '.join(columns)}) and 'Artist - Title' lines; "
            f"couldn't read: {'; '.join(bad[:3]) or 'no data rows'}",
            "table+lines",
            bad,
        )
    raise ImportFormatError(
        f"Tried 'Artist - Title' lines; couldn't read: {'; '.join(bad[:3])}", "lines", bad
    )


def parse_playlist(data: bytes) -> list[tuple[str, str]]:
    return parse_playlist_detailed(data)[0]


def deezer_playlist_id(url: str) -> int:
    m = _DEEZER_RE.match(url.strip())
    if not m:
        raise ImportFormatError("Not a Deezer playlist link", "deezer", [url.strip()])
    return int(m.group(3))


def fetch_deezer(playlist_id: int, http=requests) -> list[tuple[str, str]]:
    url = f"https://api.deezer.com/playlist/{playlist_id}/tracks?limit=1000"  # default page: 25 tracks
    unreadable = "Can't read this playlist — is it public?"
    out: list[tuple[str, str]] = []
    while url and len(out) < MAX_LINES:
        resp = http.get(url, timeout=10, allow_redirects=False)  # a redirect could point anywhere
        resp.raise_for_status()
        if resp.status_code != 200:
            raise ImportFormatError(unreadable, "deezer", [])
        body = resp.json()
        if "error" in body:
            raise ImportFormatError(unreadable, "deezer", [])
        for tr in body.get("data", []):
            artist = (tr.get("artist") or {}).get("name")
            title = tr.get("title")
            if artist and title:
                out.append((artist, title))
        url = body.get("next")
        if url and not url.startswith("https://api.deezer.com/"):
            break
    if not out:
        raise ImportFormatError(unreadable, "deezer", [])
    return out[:MAX_LINES]
