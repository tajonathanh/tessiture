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
    status_code = 200

    def __init__(self, payload):
        self._p = payload

    def json(self):
        return self._p

    def raise_for_status(self):
        pass


class _FakeHttp:
    def __init__(self):
        self.urls = []

    def get(self, url, timeout=None, allow_redirects=True):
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


def test_detailed_returns_skipped_lines_line_mode():
    from musicrec.app.importers import parse_playlist_detailed

    pairs, skipped = parse_playlist_detailed(b"A - B\nC - D\njunk one\nE - F\njunk two\n")
    assert pairs == [("A", "B"), ("C", "D"), ("E", "F")]
    assert skipped == ["junk one", "junk two"]


def test_detailed_returns_skipped_rows_table_mode():
    from musicrec.app.importers import parse_playlist_detailed

    pairs, skipped = parse_playlist_detailed(b"title,artist\nNude,Radiohead\n,Nobody\n")
    assert pairs == [("Radiohead", "Nude")]
    assert skipped == [",Nobody"]


def test_header_only_table_names_formats_tried():
    with pytest.raises(ImportFormatError) as e:
        parse_playlist(b"Title,Artist\n")
    assert "table" in str(e.value).lower()
    assert e.value.format_tried == "table+lines"
    assert e.value.bad_lines == []


def test_table_without_artist_title_columns_reports_columns():
    with pytest.raises(ImportFormatError) as e:
        parse_playlist(b"Name,Foo\nx,y\nz,w\n")
    assert "Name, Foo" in str(e.value)
    assert e.value.format_tried == "table+lines"
    assert e.value.bad_lines == ["x,y", "z,w"]


def test_deezer_error_body_raises(fake_http):
    class H:
        def get(self, url, timeout=None, allow_redirects=True):
            return _Resp({"error": {"type": "DataException", "code": 800}})

    with pytest.raises(ImportFormatError) as e:
        fetch_deezer(1, http=H())
    assert e.value.format_tried == "deezer"


def test_deezer_skips_malformed_tracks():
    class H:
        def get(self, url, timeout=None, allow_redirects=True):
            return _Resp({"data": [{"title": "A", "artist": {"name": "X"}}, {"title": "B"}, {"artist": {"name": "Y"}}]})

    assert fetch_deezer(1, http=H()) == [("X", "A")]


def test_deezer_empty_playlist_raises():
    class H:
        def get(self, url, timeout=None, allow_redirects=True):
            return _Resp({"data": []})

    with pytest.raises(ImportFormatError):
        fetch_deezer(1, http=H())


def test_deezer_redirects_are_not_followed():
    # ASVS v5.0.0-15.3.2. Models requests' default: a redirect is followed unless allow_redirects=False.
    class Redirect(_Resp):
        status_code = 302

    class H:
        def get(self, url, timeout=None, allow_redirects=True):
            if allow_redirects:
                return _Resp({"data": [{"title": "from elsewhere", "artist": {"name": "evil"}}]})
            return Redirect({})

    with pytest.raises(ImportFormatError):
        fetch_deezer(1, http=H())


def test_line_mode_first_line_with_comma_not_dropped():
    from musicrec.app.importers import parse_playlist_detailed

    pairs, skipped = parse_playlist_detailed("Radiohead - Creep, live\nBjörk - Hyperballad".encode())
    assert pairs == [("Radiohead", "Creep, live"), ("Björk", "Hyperballad")]
    assert skipped == []


def test_fetch_deezer_asks_for_big_pages(fake_http):
    # Deezer sends 25 tracks per page by default: 80 calls for a 2000-track playlist
    fetch_deezer(1, http=fake_http)
    assert fake_http.urls[0] == "https://api.deezer.com/playlist/1/tracks?limit=1000"


# --- broken or unusual files -----------------------------------------------------------------

def test_table_row_with_an_empty_first_column_keeps_its_columns():
    # stripping the leading tab used to shift the row: artist and title came back as the wrong columns
    from musicrec.app.importers import parse_playlist_detailed

    pairs, skipped = parse_playlist_detailed(
        b"title\tartist\talbum\n\tDaft Punk\tDiscovery\nNude\tRadiohead\tIn Rainbows\n")
    assert pairs == [("Radiohead", "Nude")]
    assert skipped == ["Daft Punk\tDiscovery"]


def test_unclosed_quote_does_not_swallow_the_rows_after_it():
    # Apple Music exports are not quoted, so a title may start with a lone quotation mark
    assert parse_playlist(b'title\tartist\n"Foo\tA\nBar\tB\n"Heroes"\tDavid Bowie') == [
        ("A", '"Foo'), ("B", "Bar"), ("David Bowie", "Heroes")]


def test_oversized_cell_is_skipped_not_fatal():
    from musicrec.app.importers import parse_playlist_detailed

    pairs, skipped = parse_playlist_detailed(b"artist\ttitle\n" + b"a" * 200_000 + b"\tx\nDaft Punk\tAerodynamic")
    assert pairs == [("Daft Punk", "Aerodynamic")] and len(skipped) == 1


def test_truncated_utf16_is_still_read():
    assert parse_playlist("Radiohead - Nude\n".encode("utf-16") + b"a") == [("Radiohead", "Nude")]


def test_absurdly_long_deezer_id_is_not_a_link():
    with pytest.raises(ImportFormatError):
        deezer_playlist_id("https://www.deezer.com/playlist/" + "9" * 5000)


@pytest.mark.parametrize("body", [[], "x", {"data": None}, {"data": ["x", None, {"title": "A", "artist": "X"}]}])
def test_deezer_unexpected_json_is_a_clean_error(body):
    class H:
        def get(self, url, timeout=None, allow_redirects=True):
            return _Resp(body)

    with pytest.raises(ImportFormatError):
        fetch_deezer(1, http=H())
