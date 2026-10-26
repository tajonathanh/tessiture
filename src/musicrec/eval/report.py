import json
from pathlib import Path

import polars as pl

REFERENCE = "Reference only (different data): RecSys 2018 best R-precision 0.224, NDCG 0.395."


def write_report(rows: list[dict], manifest: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    df = pl.DataFrame(rows)
    df.write_csv(out_dir / "metrics.csv")

    cols = df.columns
    fmt = lambda v: f"{v:.4f}" if isinstance(v, float) else str(v)
    table = [
        "| " + " | ".join(cols) + " |",
        "|" + "---|" * len(cols),
        *("| " + " | ".join(fmt(v) for v in row) + " |" for row in df.iter_rows()),
    ]
    md = ["# Results", "", *table, "", REFERENCE, "", "## Data manifest", "",
          "```json", json.dumps(manifest, indent=2, default=str), "```", ""]
    (out_dir / "report.md").write_text("\n".join(md), encoding="utf-8")
