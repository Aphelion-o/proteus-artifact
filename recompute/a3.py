"""Recompute the a3 retrospective-scoring numbers from studies/a3/records.jsonl.gz.

    python recompute/a3.py studies/a3

Python 3.13 standard library only. Each record is one registered comparison
under one policy: `local` (the operator-local contracts) or `default` (the
restrictive-default ablation). A comparison is eligible when it was paired and
scored without error. Groups count unique comparisons by `comparison_id`, as
the scorer does, so a comparison registered twice counts once.
"""

from __future__ import annotations

import gzip
import json
import sys
from collections import Counter
from pathlib import Path

GROUPS = ["C2-sev0", "C2-sev1", "C2-sev2", "C2-sev3", "C2-sev4", "C4", "B4", "B1"]


def frac(k: int, n: int) -> str:
    return f"{k}/{n}"


def load(study_dir: Path) -> list[dict]:
    with gzip.open(study_dir / "records.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def group_summary(rows: list[dict]) -> dict:
    unique = {
        row["comparison_id"]: row
        for row in sorted(rows, key=lambda r: r["registration_id"])
        if row["status"] is not None and row["error"] is None
    }
    reasons = Counter(
        reason
        for row in rows
        if row["pairing_status"] is not None
        for reason in row["pairing_reasons"]
    )
    return {
        "registered": len(rows),
        "eligible": len(unique),
        "statuses": Counter(row["status"] for row in unique.values()),
        "reasons": reasons,
    }


def compute(study_dir: Path) -> dict[str, str]:
    records = load(Path(study_dir))
    by_policy: dict[str, dict[str, list[dict]]] = {"local": {}, "default": {}}
    for record in records:
        by_policy[record["policy"]].setdefault(record["group"], []).append(record)
    local = {g: group_summary(rows) for g, rows in by_policy["local"].items()}
    default = {g: group_summary(rows) for g, rows in by_policy["default"].items()}

    out = {"a3.registered": str(sum(s["registered"] for s in local.values()))}
    for group in GROUPS:
        out[f"a3.{group}.eligible"] = frac(local[group]["eligible"], local[group]["registered"])
        out[f"a3.{group}.flag_local"] = str(local[group]["statuses"].get("flag", 0))
        out[f"a3.{group}.flag_default"] = str(default[group]["statuses"].get("flag", 0))
    out["a3.B1.unassessed_reason"] = ",".join(sorted(local["B1"]["reasons"]))
    return out


if __name__ == "__main__":
    target = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).resolve().parents[1] / "studies" / "a3"
    )
    print(json.dumps(compute(target), indent=2, sort_keys=True))
