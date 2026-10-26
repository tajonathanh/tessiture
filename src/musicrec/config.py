import os
from pathlib import Path

# Kept outside OneDrive so multi-GB dumps are not synced.
DEFAULT_DATA_DIR = Path.home() / "musicrec-data"


def data_dir() -> Path:
    d = Path(os.environ.get("MUSICREC_DATA", DEFAULT_DATA_DIR))
    for sub in ("raw", "processed", "cache"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d
