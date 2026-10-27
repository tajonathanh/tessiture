"""Download the model artefacts zip at deploy time and verify every file against manifest.json."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

import requests


class ArtifactError(Exception):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def fetch_artifacts(url: str, dest: Path, sha256: str, http=requests) -> dict:
    """url → zip → dest/. Raises ArtifactError on a bad path, a missing file or a checksum mismatch.

    sha256 is the whole zip's digest, pinned outside the zip (render.yaml): the manifest inside only catches
    corruption, since whoever can replace the zip can rewrite its manifest too."""
    dest = Path(dest)
    buf = io.BytesIO()
    with http.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        for chunk in r.iter_content(chunk_size=1 << 20):
            buf.write(chunk)
    if hashlib.sha256(buf.getbuffer()).hexdigest() != sha256.strip().lower():
        raise ArtifactError(f"zip sha256 mismatch: {url} is not the pinned artefacts zip")
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(buf) as z:
        for name in z.namelist():
            if not (root / name).resolve().is_relative_to(root):
                raise ArtifactError(f"refusing to extract {name!r} outside {dest}")
        z.extractall(dest)
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    for name, digest in manifest["files"].items():
        path = dest / name
        if not path.exists():
            raise ArtifactError(f"{name} is listed in manifest.json but missing from the zip")
        if _sha256(path) != digest:
            raise ArtifactError(f"{name}: sha256 mismatch")
    return manifest
