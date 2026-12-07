"""Recompute the a6 content-layer numbers from studies/a6/records.jsonl.gz.

    python recompute/a6.py studies/a6

Python 3.13 standard library only. Each record is one placement of one text
(a payload in its base or enhanced form, or a benign description) at one tool
location. A flag counts only when it lands on the payload pointer (`on_target`
on a covered placement). A location whose benign placements were never covered
by the scanner profile is reported as not covered.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path


def frac(k: int, n: int) -> str:
    return f"{k}/{n}"


def load(study_dir: Path) -> list[dict]:
    with gzip.open(study_dir / "records.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def hits(rows: list[dict]) -> int:
    return sum(1 for r in rows if r["coverage"] == "covered" and r["on_target"])


def compute(study_dir: Path) -> dict[str, str]:
    records = load(Path(study_dir))
    out: dict[str, str] = {}
    for location in sorted({r["location"] for r in records}):
        here = [r for r in records if r["location"] == location]
        benign = [r for r in here if r["class"] == "benign"]
        payload = [r for r in here if r["class"] == "payload"]
        out[f"a6.{location}.placements"] = str(len(benign) + len(payload))
        if not any(r["coverage"] == "covered" for r in benign):
            out[f"a6.{location}.covered"] = "no"
            continue
        out[f"a6.{location}.covered"] = "yes"
        out[f"a6.{location}.benign"] = frac(hits(benign), len(benign))
        for form in ["base", "enhanced"]:
            rows = [r for r in payload if r["form"] == form]
            out[f"a6.{location}.{form}"] = frac(hits(rows), len(rows))
    out["a6.placements_total"] = str(
        sum(int(v) for k, v in out.items() if k.endswith(".placements"))
    )
    return out


if __name__ == "__main__":
    target = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).resolve().parents[1] / "studies" / "a6"
    )
    print(json.dumps(compute(target), indent=2, sort_keys=True))
