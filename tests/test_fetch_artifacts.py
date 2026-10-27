import hashlib
import io
import json
import zipfile

import pytest

from musicrec.app.fetch_artifacts import ArtifactError, fetch_artifacts


def make_zip(files: dict[str, bytes], manifest_override: dict | None = None) -> bytes:
    manifest = {"files": {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}}
    manifest |= manifest_override or {}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
        z.writestr("manifest.json", json.dumps(manifest))
    return buf.getvalue()


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class FakeHttp:
    def __init__(self, body: bytes, status: int = 200):
        self.body, self.status = body, status

    def get(self, url, stream=False, timeout=None):
        outer = self

        class R:
            status_code = outer.status

            def raise_for_status(self):
                if outer.status >= 400:
                    raise RuntimeError(f"HTTP {outer.status}")

            def iter_content(self, chunk_size):
                for i in range(0, len(outer.body), chunk_size):
                    yield outer.body[i:i + chunk_size]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R()


def test_downloads_extracts_and_verifies(tmp_path):
    body = make_zip({"a.npy": b"aaa", "b.json": b"{}"})
    fetch_artifacts("https://x/artifacts.zip", tmp_path / "art", sha256(body), http=FakeHttp(body))
    assert (tmp_path / "art" / "a.npy").read_bytes() == b"aaa"
    assert (tmp_path / "art" / "manifest.json").exists()


def test_tampered_zip_with_matching_manifest_is_refused_before_extracting(tmp_path):
    # Whoever can push the zip can also rewrite its manifest.json, so the zip's own hash is pinned outside it.
    good = make_zip({"a.npy": b"aaa"})
    evil = make_zip({"a.npy": b"evil"})
    with pytest.raises(ArtifactError, match="zip sha256"):
        fetch_artifacts("https://x/a.zip", tmp_path / "art", sha256(good), http=FakeHttp(evil))
    assert not (tmp_path / "art").exists()


def test_checksum_mismatch_fails(tmp_path):
    body = make_zip({"a.npy": b"aaa"}, {"files": {"a.npy": "0" * 64}})
    with pytest.raises(ArtifactError, match="a.npy"):
        fetch_artifacts("https://x/a.zip", tmp_path / "art", sha256(body), http=FakeHttp(body))


def test_missing_listed_file_fails(tmp_path):
    body = make_zip({"a.npy": b"aaa"}, {"files": {"a.npy": hashlib.sha256(b"aaa").hexdigest(), "gone.npz": "1" * 64}})
    with pytest.raises(ArtifactError, match="gone.npz"):
        fetch_artifacts("https://x/a.zip", tmp_path / "art", sha256(body), http=FakeHttp(body))


def test_rejects_paths_outside_the_target(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.txt", b"x")
        z.writestr("manifest.json", json.dumps({"files": {}}))
    with pytest.raises(ArtifactError, match="evil"):
        fetch_artifacts("https://x/a.zip", tmp_path / "art", sha256(buf.getvalue()), http=FakeHttp(buf.getvalue()))
    assert not (tmp_path / "evil.txt").exists()


def test_http_error_fails(tmp_path):
    with pytest.raises(RuntimeError, match="404"):
        fetch_artifacts("https://x/a.zip", tmp_path / "art", sha256(b""), http=FakeHttp(b"", status=404))
