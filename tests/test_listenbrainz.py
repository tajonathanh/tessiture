import io
import json
import tarfile
from datetime import datetime, timezone

import pytest
import zstandard

from musicrec.data import listenbrainz as lb
from musicrec.data.listenbrainz import ChecksumError, parse_dump, track_key


def test_track_key_drops_version_suffix():
    assert track_key("The Beatles", "Let It Be - Remastered 2009") == "the beatles\tlet it be"


def test_track_key_drops_features_and_brackets():
    assert track_key("Drake feat. Rihanna", "Take Care (feat. Rihanna)") == "drake\ttake care"


def test_track_key_keeps_accents_and_collapses_space():
    assert track_key("  Björk ", "All  is Full of Love") == "björk\tall is full of love"


def test_track_key_empty_is_none():
    assert track_key("", "x") is None
    assert track_key("a", "(live)") is None


def listen(user, ts, artist, title):
    return json.dumps(
        {"user_name": user, "timestamp": ts,
         "track_metadata": {"artist_name": artist, "track_name": title, "additional_info": {}}}
    )


def make_dump(path, lines):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        data = "\n".join(lines).encode() + b"\n"
        info = tarfile.TarInfo("dump-1-incremental/listens/2026/10.listens")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
        lic = b"CC0"
        info = tarfile.TarInfo("dump-1-incremental/COPYING")
        info.size = len(lic)
        tar.addfile(info, io.BytesIO(lic))
    path.write_bytes(zstandard.ZstdCompressor().compress(raw.getvalue()))
    return path


def test_parse_dump_skips_bad_lines_and_dedupes(tmp_path):
    ts = 1_790_000_000
    lines = [
        listen("u", ts, "A", "One"),
        listen("u", ts, "A", "One"),  # duplicate (dumps can overlap)
        listen("u", ts + 60, "A", "Two"),
        listen("v", ts, "B", "Three"),
        listen("v", ts, "", "No artist"),
        "{not json",
        '{"user_name": "u", "timestamp": 1, "track_metadata": null}',
    ]
    df, counts = parse_dump(make_dump(tmp_path / "d.tar.zst", lines))
    assert counts == {"listens": 4, "skipped_no_track": 1, "skipped_malformed": 2}
    assert df.height == 3
    assert df.columns == ["user", "listened_at", "track"]
    assert df.sort("user", "listened_at")["track"].to_list() == ["a\tone", "a\ttwo", "b\tthree"]
    assert df["listened_at"][0] == datetime.fromtimestamp(ts, timezone.utc)


class FakeResp:
    def __init__(self, body=b"", text="", headers=None):
        self.content, self.text, self.headers = body, text, headers or {}

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def test_download_rejects_bad_checksum(tmp_path, monkeypatch):
    def fake_get(url, **kw):
        return FakeResp(text="0" * 64) if url.endswith(".sha256") else FakeResp(body=b"data")

    monkeypatch.setattr(lb.requests, "get", fake_get)
    with pytest.raises(ChecksumError):
        lb.download("https://x/dir/f.tar.zst", tmp_path)
    assert not (tmp_path / "f.tar.zst").exists()


def test_list_incremental_dumps_skips_near_empty_and_returns_newest_first(monkeypatch):
    index = '<a href="listenbrainz-dump-1-20261024-000002-incremental/"> <a href="listenbrainz-dump-2-20261025-000002-incremental/"> <a href="listenbrainz-dump-3-20261025-000003-incremental/">'
    sizes = {"1": 300_000_000, "2": 290_000_000, "3": 2_843}

    monkeypatch.setattr(lb.requests, "get", lambda url, **kw: FakeResp(text=index))
    monkeypatch.setattr(
        lb.requests, "head",
        lambda url, **kw: FakeResp(headers={"Content-Length": str(sizes[url.split("dump-")[2][0]])}),
    )
    urls = lb.list_incremental_dumps(2)
    assert [u.rsplit("/", 1)[1] for u in urls] == [
        "listenbrainz-listens-dump-2-20261025-000002-incremental.tar.zst",
        "listenbrainz-listens-dump-1-20261024-000002-incremental.tar.zst",
    ]
