import pytest

from musicrec.data.apple import apple_sessions, read_play_activity

HEADER = "Artist Name,Song Name,Event Start Timestamp,Play Duration Milliseconds,Other\n"


def write_csv(path, rows, header=HEADER):
    path.write_text(header + "".join(rows), encoding="utf-8")
    return path


def test_reads_plays_and_drops_short_skips(tmp_path):
    csv = write_csv(tmp_path / "p.csv", [
        "Daft Punk,One More Time,2026-01-01T10:00:00.000Z,320000,x\n",
        "Daft Punk,Aerodynamic,2026-01-01T10:05:00.000Z,5000,x\n",  # skipped after 5 s
        ",No Artist,2026-01-01T10:06:00.000Z,200000,x\n",
    ])
    df = read_play_activity(csv)
    assert df.columns == ["user", "listened_at", "track"]
    assert df["track"].to_list() == ["daft punk\tone more time"]


def test_unknown_columns_fail_with_the_columns_found(tmp_path):
    csv = write_csv(tmp_path / "p.csv", ["a,b\n"], header="Foo,Bar\n")
    with pytest.raises(ValueError, match="Foo"):
        read_play_activity(csv)


def test_apple_sessions_uses_the_same_session_rules(tmp_path):
    rows = [f"Artist,Song {i},2026-01-01T10:{i:02d}:00.000Z,200000,x\n" for i in range(6)]
    rows += [f"Artist,Song {i},2026-01-02T10:{i:02d}:00.000Z,200000,x\n" for i in range(3)]  # too short
    sessions, counts = apple_sessions(write_csv(tmp_path / "p.csv", rows))
    assert sessions["user"].to_list() == ["me"]
    assert sessions["tracks"][0].to_list() == [f"artist\tsong {i}" for i in range(6)]
    assert counts == {"rows": 9, "plays": 9, "sessions": 1}
