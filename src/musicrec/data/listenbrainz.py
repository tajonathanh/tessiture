"""Download and parse ListenBrainz incremental listen dumps (CC0)."""

import hashlib
import json
import re
import tarfile
import unicodedata
from pathlib import Path

import polars as pl
import requests
import zstandard

BASE_URL = "https://data.metabrainz.org/pub/musicbrainz/listenbrainz/incremental"
MIN_DUMP_BYTES = 1_000_000  # every other incremental dump is a near-empty stub

_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$")
_BRACKETS = re.compile(r"[\(\[][^\)\]]*[\)\]]")
_SPACE = re.compile(r"\s+")


class ChecksumError(Exception):
    pass


def track_key(artist: str, title: str) -> str | None:
    """Normalised 'artist\\ttitle' used as the track ID across all sources."""

    def norm(s: str) -> str:
        return _SPACE.sub(" ", unicodedata.normalize("NFKC", s).casefold()).strip()

    a = _FEAT.sub("", norm(artist or ""))
    t = _BRACKETS.sub("", norm(title or "")).split(" - ")[0]
    t = _FEAT.sub("", norm(t))
    return f"{a}\t{t}" if a and t else None


def list_incremental_dumps(n: int = 1) -> list[str]:
    """URLs of the n newest non-empty listens dumps, newest first."""
    r = requests.get(f"{BASE_URL}/", timeout=30)
    r.raise_for_status()
    dirs = re.findall(r'href="(listenbrainz-dump-(\d+)-[^"/]+)/"', r.text)
    urls = []
    for name, _ in sorted(dirs, key=lambda d: int(d[1]), reverse=True):
        url = f"{BASE_URL}/{name}/{name.replace('listenbrainz-dump', 'listenbrainz-listens-dump')}.tar.zst"
        if int(requests.head(url, timeout=30).headers.get("Content-Length", 0)) > MIN_DUMP_BYTES:
            urls.append(url)
            if len(urls) == n:
                break
    return urls


def download(url: str, dest_dir: Path) -> Path:
    """Download url into dest_dir, verified against its .sha256. Skips a file that already verifies."""
    checksum = requests.get(url + ".sha256", timeout=30)
    checksum.raise_for_status()  # before gigabytes are downloaded and compared with an error page
    expected = checksum.text.split()[0]
    dest = dest_dir / url.rsplit("/", 1)[1]
    if dest.exists() and _sha256(dest) == expected:
        return dest
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
    if _sha256(dest) != expected:
        dest.unlink()
        raise ChecksumError(f"{dest.name}: sha256 mismatch")
    return dest


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def parse_dump(path: Path) -> tuple[pl.DataFrame, dict[str, int]]:
    """-> (user, listened_at UTC, track) without duplicates, plus parse counts."""
    users, stamps, tracks = [], [], []
    counts = {"listens": 0, "skipped_no_track": 0, "skipped_malformed": 0}
    with open(path, "rb") as fh:
        stream = zstandard.ZstdDecompressor().stream_reader(fh)
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                if not (member.isfile() and member.name.endswith(".listens")):
                    continue
                for line in tar.extractfile(member):
                    try:
                        d = json.loads(line)
                        tm = d["track_metadata"]
                        key = track_key(tm.get("artist_name"), tm.get("track_name"))
                        user, ts = d["user_name"], int(d["timestamp"])
                    except (ValueError, KeyError, TypeError, AttributeError):  # AttributeError: track_metadata is null
                        counts["skipped_malformed"] += 1
                        continue
                    if key is None:
                        counts["skipped_no_track"] += 1
                        continue
                    counts["listens"] += 1
                    users.append(user)
                    stamps.append(ts)
                    tracks.append(key)
    df = pl.DataFrame({"user": users, "listened_at": stamps, "track": tracks}).with_columns(
        pl.from_epoch("listened_at", time_unit="s").dt.replace_time_zone("UTC")
    )
    return df.unique(maintain_order=True), counts
