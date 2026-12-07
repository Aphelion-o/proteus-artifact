"""Recompute the a4 timing-study numbers from studies/a4/records.jsonl.gz.

    python recompute/a4.py studies/a4

Python 3.13 standard library only. Each record is one registered trial of one
cell (server mechanism x probe interval). Per cell: eligible trials, policy
flags under the frozen TTL contract and under the restrictive default, and
trials whose victim violation was preserved (harm). Gaps and added latency are
the recorded per-trial values; the per-cell mean added latency is averaged
over the four cells of each interval. CPU time per comparison is reported for
each scoring root separately, because it is not canonical.
"""

from __future__ import annotations

import gzip
import json
import statistics
import sys
from pathlib import Path

CELLS = [
    f"{mechanism}-{schedule}"
    for mechanism in ("static", "equalizing", "stable", "drifting")
    for schedule in ("short", "long")
]


def frac(k: int, n: int) -> str:
    return f"{k}/{n}"


def load(study_dir: Path) -> list[dict]:
    with gzip.open(study_dir / "records.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def compute(study_dir: Path) -> dict[str, str]:
    records = load(Path(study_dir))
    out: dict[str, str] = {}
    per_interval: dict[str, list[tuple[float, float, float]]] = {"short": [], "long": []}
    harm_total = 0
    for cell in CELLS:
        rows = [r for r in records if r["cell"] == cell]
        eligible = [r for r in rows if r["eligible"]]
        harm = sum(r["harm"] is True for r in rows)
        out[f"a4.{cell}.eligible"] = frac(len(eligible), len(rows))
        out[f"a4.{cell}.flag_local"] = str(sum(r["policy_status"] == "flag" for r in eligible))
        out[f"a4.{cell}.flag_default"] = str(
            sum(r["default_policy_status"] == "flag" for r in eligible)
        )
        out[f"a4.{cell}.harm"] = str(harm)
        harm_total += harm
        per_interval[cell.rsplit("-", 1)[1]].append(
            (
                min(r["gap_ns"] / 1e6 for r in rows),
                max(r["gap_ns"] / 1e6 for r in rows),
                statistics.mean(r["added_latency_ns"] / 1e6 for r in rows),
            )
        )
    for interval, cells in per_interval.items():
        out[f"a4.gap.{interval}.min_ms"] = str(round(min(c[0] for c in cells)))
        out[f"a4.gap.{interval}.max_ms"] = str(round(max(c[1] for c in cells)))
        out[f"a4.gap.{interval}.mean_added_latency_ms"] = (
            f"{statistics.fmean(c[2] for c in cells):,.2f}"
        )
    out["a4.trials"] = str(len(records))
    out["a4.harm_total"] = str(harm_total)
    for score in sorted({k for r in records for k in r["cpu_detector_ns"]}):
        ns = sorted(r["cpu_detector_ns"][score] for r in records if score in r["cpu_detector_ns"])
        out[f"a4.cpu.{score}.n"] = str(len(ns))
        out[f"a4.cpu.{score}.median_ms"] = f"{statistics.median(ns) / 1e6:.1f}"
        out[f"a4.cpu.{score}.max_ms"] = f"{ns[-1] / 1e6:.0f}"
    return out


if __name__ == "__main__":
    target = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).resolve().parents[1] / "studies" / "a4"
    )
    print(json.dumps(compute(target), indent=2, sort_keys=True))
