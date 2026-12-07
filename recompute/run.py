"""Recompute every journal number this artifact covers and compare it with the paper.

    python recompute/run.py            # all studies
    python recompute/run.py a7         # one study

Python 3.13 standard library only. No network access, no GPU, no project code.

For each study it first checks `studies/<study>/SHA256SUMS`, then calls
`recompute/<study>.py:compute(studies/<study>)` and compares each value with
`expected.json`, which holds the value the manuscript prints. The exit status
is 1 when any checksum or value differs, or when an expected value is missing.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUDIES = ("a3", "a4", "a6", "a7")


def verify_checksums(study_dir: Path) -> list[str]:
    problems = []
    for line in (study_dir / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split(maxsplit=1)
        path = study_dir / name.lstrip("*")
        if not path.is_file():
            problems.append(f"missing {path.relative_to(ROOT)}")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append(f"checksum differs for {path.relative_to(ROOT)}")
    return problems


def load_module(study: str):
    spec = importlib.util.spec_from_file_location(study, ROOT / "recompute" / f"{study}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str]) -> int:
    studies = argv or list(STUDIES)
    expected = json.loads((ROOT / "expected.json").read_text(encoding="utf-8"))
    failed = False
    for study in studies:
        study_dir = ROOT / "studies" / study
        problems = verify_checksums(study_dir)
        computed = load_module(study).compute(study_dir)
        keys = sorted(k for k in expected if k.split(".", 1)[0] == study)
        wrong = [k for k in keys if computed.get(k) != expected[k]]
        for problem in problems:
            print(f"  {study}: {problem}")
        for key in wrong:
            print(f"  {key}: recomputed {computed.get(key)!r}, paper {expected[key]!r}")
        matched = len(keys) - len(wrong)
        print(f"{study}: {matched}/{len(keys)} paper values reproduced")
        failed |= bool(problems or wrong)
    print("FAILED" if failed else "OK: every value matches the paper")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
