from pathlib import Path

import pytest

from musicrec.app.importers import (
    ImportFormatError,
    deezer_playlist_id,
    fetch_deezer,
    parse_playlist,
)

FIX = Path(__file__).parent / "fixtures"


def read(name):
    return (FIX / name).read_bytes()


class _Resp:
    def __init__(self, payload):
        self._p = payload

    def json(self):
        return self._p

    def raise_for_status(self):
        pass


class _FakeHttp:
    def __init__(self):
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        if "page2" in url:
            return _Resp({"data": [{"title": "C", "artist": {"name": "Z"}}]})
        return _Resp(
            {
                "data": [
                    {"title": "A", "artist": {"name": "X"}},
                    {"title": "B", "artist": {"name": "Y"}},
                ],
                "next": "https://api.deezer.com/playlist/1/tracks?page2",
            }
        )


@pytest.fixture
def fake_http():
    return _FakeHttp()


def test_apple_txt_utf16_tab():
    assert parse_playlist(read("apple_export.txt"))[:1] == [("Radiohead", "Weird Fishes / Arpeggi")]


def test_tunemymusic_csv():
    assert ("Daft Punk", "One More Time") in parse_playlist(read("tunemymusic.csv"))


def test_generic_csv_header_aliases():
    assert parse_playlist(b"title,artist\nNude,Radiohead\n") == [("Radiohead", "Nude")]


def test_french_excel_csv_semicolon_crlf_bom():
    data = "﻿Artiste;Titre\r\nStromae;Alors on danse\r\n".encode("utf-8")
    assert parse_playlist(data) == [("Stromae", "Alors on danse")]


def test_plain_lines_hyphen_and_en_dash():
    assert parse_playlist("Muse - Uprising\nDaft Punk – Around the World\n".encode()) == [
        ("Muse", "Uprising"),
        ("Daft Punk", "Around the World"),
    ]


def test_unreadable_reports_first_three_bad_lines():
    with pytest.raises(ImportFormatError) as e:
        parse_playlist(b"just words\nno separator\nmore\nand more\n")
    assert e.value.bad_lines == ["just words", "no separator", "more"]


def test_too_many_lines_rejected():
    with pytest.raises(ImportFormatError):
        parse_playlist(("a - b\n" * 2001).encode())


def test_too_many_bytes_rejected():
    with pytest.raises(ImportFormatError):
        parse_playlist(b"a - b\n" * 200_000)


def test_deezer_id_parsing():
    assert deezer_playlist_id("https://www.deezer.com/fr/playlist/53362031") == 53362031
    with pytest.raises(ImportFormatError):
        deezer_playlist_id("https://evil.example/playlist/1")


def test_fetch_deezer_follows_pagination(fake_http):
    assert len(fetch_deezer(1, http=fake_http)) == 3
    assert len(fake_http.urls) == 2
