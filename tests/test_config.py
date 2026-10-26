from musicrec.config import data_dir


def test_data_dir_reads_env_and_creates_subdirs(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSICREC_DATA", str(tmp_path / "d"))
    d = data_dir()
    assert d == tmp_path / "d"
    assert all((d / sub).is_dir() for sub in ("raw", "processed", "cache"))
