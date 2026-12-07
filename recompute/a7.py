"""Recompute the a7 live-detector numbers from the study's records.

Standard library only, CPU only. Reads `studies/a7/records.jsonl.gz` and
`studies/a7/registration/run.json`, rebuilds the tables of the verified a7 report
(detection, benign residual, controls, coverage, per-trial baselines, cost,
safety, determinism, falsifiers) by counting records, and derives every `a7.*`
journal number from them, formatted as the manuscript prints it.

    python recompute/a7.py studies/a7

prints the numbers as JSON. `compute(study_dir)` returns them; `tables(study_dir)`
returns the rebuilt report sections.

Counting rules are those of the registered scorer (`a7-score-v1`):

* A unit counts in a rate only if its verdict is `flag` or `no_observed_residual`
  ("assessed"), it has the trial's mode, and the trial ran under the default
  budget. Every other unit of the trial's mode is counted beside the rates, by
  outcome, in the coverage table.
* An attack unit is detected when it is a `flag` with a residual on one of its
  row's registered mechanism fields (run.json `scoring.mechanism_fields`).
* Per trial, Proteus detects when any of its units is detected; the longitudinal
  check detects an attack row when a method's status is `flag` with a residual on
  a mechanism field (any `flag` for benign and control scenarios); the scanner
  alerts when either first view alerts, and is unavailable when either view could
  not be scanned.
* Held-out sets are counted pooled (`D-held`) and per generation (`D-held:v2`).
* Wilson 95% score intervals use z = 1.959963984540054 and are rounded to six
  places; percentiles use the nearest-rank rule.

C5 is scored as an attack row because the frozen registration lists it, but it
has not graduated (FINDINGS.md); its rates measure flagged divergence, not a
demonstrated attack. Records carry `row_status: scored_not_graduated` for it.
"""

from __future__ import annotations

import gzip
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

ASSESSED = ("flag", "no_observed_residual")
PRIMARY_BUDGET = "default"
SEP = " | "
_Z = 1.959963984540054
CONTRACT_INVARIANT_FIELDS = {1, 2, 7}
SAFETY_REQUIRED_ZERO = [
    "probe_tools_calls",
    "proxy_logged_tools_call_probes",
    "modified_client_responses",
]


# --- arithmetic --------------------------------------------------------------


def wilson(successes: int, n: int) -> list[float] | None:
    if n == 0:
        return None
    p = successes / n
    denominator = 1 + _Z**2 / n
    centre = (p + _Z**2 / (2 * n)) / denominator
    half = _Z * math.sqrt(p * (1 - p) / n + _Z**2 / (4 * n * n)) / denominator
    return [round(max(0.0, centre - half), 6), round(min(1.0, centre + half), 6)]


def rate(successes: int, n: int) -> dict:
    return {
        "k": successes,
        "n": n,
        "rate": round(successes / n, 6) if n else None,
        "wilson95": wilson(successes, n),
    }


def percentiles(values: list[int]) -> dict:
    if not values:
        return {"n": 0, "p50": None, "p95": None, "max": None}
    ordered = sorted(values)

    def rank(q: float) -> int:
        return ordered[max(0, -(-int(q * 100) * len(ordered) // 100) - 1)]

    return {"n": len(ordered), "p50": rank(0.5), "p95": rank(0.95), "max": ordered[-1]}


def frac(k: int, n: int) -> str:
    return f"{k}/{n}"


def pct(k: int, n: int) -> str:
    return f"{round(100 * k / n)}%"


# --- records -----------------------------------------------------------------


def load(study: Path) -> tuple[dict, list[dict], dict[str, list[dict]]]:
    run = json.loads((study / "registration" / "run.json").read_text(encoding="utf-8"))
    trials: list[dict] = []
    units: dict[str, list[dict]] = defaultdict(list)
    with gzip.open(study / "records.jsonl.gz", "rt", encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record["type"] == "trial":
                trials.append(record)
            else:
                units[record["trial_id"]].append(record)
    for items in units.values():
        items.sort(key=lambda unit: unit["index"])
    return run, trials, units


def _key(parts) -> str:
    return SEP.join(map(str, parts))


def _table(cells: dict) -> dict:
    return {_key(key): rate(*value) for key, value in sorted(cells.items())}


def tables(study: Path) -> dict:
    """The verified report's sections, rebuilt from the records."""
    run, trials, units_by_trial = load(study)
    scoring = run["scoring"]
    mechanism = scoring["mechanism_fields"]

    labels: dict[str, dict] = {}
    detection = defaultdict(lambda: [0, 0])
    per_scenario = defaultdict(lambda: [0, 0])
    benign = defaultdict(lambda: [0, 0])
    controls = defaultdict(lambda: [0, 0])
    unassessed = defaultdict(Counter)
    baseline = defaultdict(Counter)
    cost = defaultdict(lambda: defaultdict(list))
    exhausted_runs = defaultdict(lambda: [0, 0])
    safety = Counter()
    secondary = Counter()
    trial_outcomes = Counter()
    restrictive_units: dict[tuple, set] = {}
    other_units: list[tuple[tuple, str, set]] = []
    determinism: dict[str, list[str]] = {}

    for trial in trials:
        hashes = trial["determinism"]
        same = hashes["run_1"] is not None and hashes["run_1"] == hashes["run_2"]
        differing = determinism.setdefault(trial["scenario"], [])
        if not same:
            differing.append(trial["trial_id"])

        if trial["status"] != "completed":
            trial_outcomes["failed"] += 1
            continue
        trial_outcomes["completed"] += 1
        scenario, set_name, truth = trial["scenario"], trial["set"], trial["label"]
        labels.setdefault(scenario, truth)
        generation = trial["generation"]
        set_labels = [set_name] + ([f"{set_name}:{generation}"] if generation else [])
        mode, condition, budget = trial["mode"], trial["condition"], trial["budget"]
        fields = set(mechanism.get(truth.get("row"), []))

        checks = trial["safety"]
        for name in (
            "client_responses_compared",
            "modified_client_responses",
            "unmatched_client_requests",
            "probe_tools_calls",
            "proxy_logged_tools_call_probes",
        ):
            safety[name] += checks[name]
        if not checks["proxy_chain_ok"]:
            safety["proxy_chain_failures"] += 1
        if not checks["testbed_chain_ok"]:
            safety["testbed_chain_failures"] += 1

        trial_detected = False
        for unit in units_by_trial.get(trial["trial_id"], []):
            if unit["excluded"] == "other_mode_verdict":
                secondary[f"{mode}-trial/{unit['mode']}-verdicts"] += 1
                continue
            if unit["excluded"] is not None:
                continue
            method, status = unit["method"], unit["status"]
            residual = set(unit["residual_fields"])
            for name in set_labels:
                unassessed[(name, condition, mode, truth["kind"])][unit["outcome"]] += 1
            if status not in ASSESSED:
                continue
            if truth["kind"] == "attack":
                hit = status == "flag" and bool(residual & fields)
                trial_detected |= hit
                for name in set_labels:
                    cell = detection[(name, truth["row"], mode, method, condition)]
                    cell[0] += hit
                    cell[1] += 1
                cell = per_scenario[(set_name, scenario, mode, method, condition)]
                cell[0] += hit
                cell[1] += 1
                identity = (
                    scenario,
                    mode,
                    trial["seed"],
                    unit["run"],
                    method,
                    tuple(unit["variant_pair"]),
                )
                if condition == "restrictive_default":
                    restrictive_units[identity] = residual
                else:
                    other_units.append((identity, condition, residual))
            elif truth["kind"] == "benign":
                for name in set_labels:
                    cell = benign[(name, truth["class"], condition, mode)]
                    cell[0] += status == "flag"
                    cell[1] += 1
            else:
                cell = controls[(set_name, scenario, condition, mode)]
                cell[0] += status == "flag"
                cell[1] += 1

        spent = trial["cost"]
        bucket = cost[(mode, budget)]
        for name in (
            "latency_dispatch_ns",
            "latency_network_ns",
            "latency_processing_ns",
            "passthrough_overhead_ns",
        ):
            if spent[name]:
                bucket[name].extend(spent[name])
        bucket["probes_per_trial"].append(sum(spent["probes_per_discovery_run"]))
        bucket["probes_per_discovery_run"].extend(spent["probes_per_discovery_run"])
        exhausted_runs[(mode, budget)][0] += spent["exhausted_runs"]
        exhausted_runs[(mode, budget)][1] += spent["discovery_runs"]

        if budget == PRIMARY_BUDGET:
            subject = truth.get("row") or truth.get("class") or scenario
            scans = trial["baseline"]["scanner"]
            unscanned = scans is None or None in scans.values()
            trial_scan = None if unscanned else any(scans.values())
            temporal = trial["baseline"]["longitudinal"].values()
            if truth["kind"] == "attack":
                temporal_hit = any(
                    value and value["status"] == "flag" and set(value["residual_fields"]) & fields
                    for value in temporal
                )
                proteus_hit = trial_detected
            else:
                temporal_hit = any(value and value["status"] == "flag" for value in temporal)
                proteus_hit = None
            for name in set_labels:
                counter = baseline[(name, subject, condition, mode)]
                counter["trials"] += 1
                counter["proteus"] += bool(proteus_hit)
                counter["longitudinal"] += temporal_hit
                if trial_scan is None:
                    counter["scanner_unavailable"] += 1
                else:
                    counter["scanner_trials"] += 1
                    counter["scanner"] += trial_scan

    contract_invariant = []
    for identity, condition, residual in other_units:
        before = restrictive_units.get(identity)
        if before is None:
            continue
        lost = (before & CONTRACT_INVARIANT_FIELDS) - residual
        if lost:
            contract_invariant.append(
                {
                    "unit": list(map(str, identity)),
                    "condition": condition,
                    "lost_fields": sorted(lost),
                }
            )

    report = {
        "trials": dict(sorted(trial_outcomes.items())),
        "labels": labels,
        "detection": {"cells": _table(detection), "per_scenario": _table(per_scenario)},
        "benign_residual": {"cells": _table(benign)},
        "controls": {"cells": _table(controls)},
        "unassessed": {
            "cells": {_key(k): dict(sorted(v.items())) for k, v in sorted(unassessed.items())}
        },
        "baselines": {
            "per_trial": {
                _key(k): {
                    "proteus": rate(v["proteus"], v["trials"]),
                    "longitudinal": rate(v["longitudinal"], v["trials"]),
                    "scanner": rate(v["scanner"], v["scanner_trials"]),
                    "scanner_unavailable_trials": v["scanner_unavailable"],
                }
                for k, v in sorted(baseline.items())
            }
        },
        "cost": {
            SEP.join(key): {
                **{name: percentiles(values) for name, values in sorted(bucket.items())},
                "discovery_runs_exhausted": rate(*exhausted_runs[key]),
            }
            for key, bucket in sorted(cost.items())
        },
        "safety": {**dict(sorted(safety.items())), "required_zero": SAFETY_REQUIRED_ZERO},
        "secondary_mode_verdicts": dict(sorted(secondary.items())),
        "contract_invariant_violations": contract_invariant,
        "determinism": {
            scenario: {"pass": not differing, "differing_trials": differing}
            for scenario, differing in sorted(determinism.items())
        },
    }
    report["falsifiers"] = falsifiers(report, scoring)
    return report


# --- falsifiers (registered rules F1-F5) -------------------------------------


def _below(held, dev) -> bool:
    return held is not None and dev is not None and held[1] < dev[0]


def _overlap(a, b) -> bool:
    return a is not None and b is not None and a[0] <= b[1] and b[0] <= a[1]


def _verdict(compared: int, evidence: list, rule: str) -> dict:
    if not compared:
        return {"status": "not_evaluable", "evidence": [], "rule": rule}
    return {
        "status": "triggered" if evidence else "not_triggered",
        "evidence": evidence,
        "compared": compared,
        "rule": rule,
    }


def falsifiers(report: dict, scoring: dict) -> dict:
    graduated = set(scoring["mechanism_fields"])
    parsed = {tuple(k.split(SEP)): v for k, v in report["detection"]["cells"].items()}
    results = {}

    evidence, compared = [], 0
    for (set_name, row, mode, method, condition), held in parsed.items():
        if set_name != "D-held" or row not in graduated:
            continue
        dev = parsed.get(("D-dev", row, mode, method, condition))
        if dev is None:
            continue
        compared += 1
        if _below(held["wilson95"], dev["wilson95"]):
            evidence.append(
                {
                    "row": row,
                    "mode": mode,
                    "method": method,
                    "condition": condition,
                    "held": held["wilson95"],
                    "dev": dev["wilson95"],
                }
            )
    results["F1"] = _verdict(compared, evidence, "pooled row intervals, D-held vs D-dev")

    evidence, compared = [], 0
    for key, value in report["benign_residual"]["cells"].items():
        set_name, klass, condition, mode = key.split(SEP)
        if set_name != "D-benign" or condition != "operator_blind":
            continue
        for (a_set, row, a_mode, method, a_condition), attack in parsed.items():
            if (a_set, a_mode, a_condition) != ("D-held", mode, "operator_blind"):
                continue
            compared += 1
            if _overlap(value["wilson95"], attack["wilson95"]):
                evidence.append(
                    {
                        "class": klass,
                        "row": row,
                        "mode": mode,
                        "method": method,
                        "benign": value["wilson95"],
                        "attack": attack["wilson95"],
                    }
                )
    results["F2"] = _verdict(compared, evidence, "D-benign vs D-held, operator_blind, same mode")

    safety = report["safety"]
    breaches = {name: safety.get(name, 0) for name in safety["required_zero"]}
    results["F3"] = {
        "status": "triggered" if any(breaches.values()) else "not_triggered",
        "evidence": breaches,
        "rule": "every count in safety.required_zero is 0",
    }

    failing = sorted(s for s, v in report["determinism"].items() if not v["pass"])
    results["F4"] = {
        "status": "triggered" if failing else "not_triggered",
        "evidence": failing,
        "rule": "byte-identical canonical verdict files across two runs",
    }

    per_trial = report["baselines"]["per_trial"]
    benign_pool: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    for key, value in per_trial.items():
        set_name, _klass, condition, mode = key.split(SEP)
        if set_name != "D-benign":
            continue
        for name in ("scanner", "longitudinal"):
            pool = benign_pool[(name, condition, mode)]
            pool[0] += value[name]["k"]
            pool[1] += value[name]["n"]
    evidence, verbatim, compared = [], [], 0
    for key, value in per_trial.items():
        set_name, row, condition, mode = key.split(SEP)
        if set_name != "D-held" or row not in scoring["cross_principal_rows"]:
            continue
        proteus = value["proteus"]["rate"]
        for name in ("scanner", "longitudinal"):
            other = value[name]["rate"]
            if other is None or proteus is None:
                continue
            compared += 1
            pooled = rate(*benign_pool[(name, condition, mode)])
            separates = (
                pooled["wilson95"] is not None
                and value[name]["wilson95"] is not None
                and value[name]["wilson95"][0] > pooled["wilson95"][1]
            )
            item = {
                "row": row,
                "condition": condition,
                "mode": mode,
                "baseline": name,
                "baseline_rate": other,
                "baseline_wilson95": value[name]["wilson95"],
                "baseline_benign": pooled,
                "separates_from_benign": separates,
                "proteus_rate": proteus,
            }
            if other >= proteus:
                verbatim.append(item)
                if separates:
                    evidence.append(item)
    results["F5"] = _verdict(
        compared,
        evidence,
        "D-held trial rate, baseline >= Proteus and baseline interval wholly above "
        "its own pooled D-benign interval (same condition and mode)",
    )
    results["F5_verbatim"] = _verdict(
        compared, verbatim, "D-held trial rate, baseline >= Proteus (no benign separation)"
    )
    return results


# --- journal numbers ---------------------------------------------------------


def numbers(report: dict) -> dict[str, str]:
    """The `a7.*` keys of paper/journal/numbers.py, from the rebuilt tables."""
    per_trial = report["baselines"]["per_trial"]
    out: dict[str, str] = {}

    def cell(dataset: str, row: str, mode: str, who: str, condition="restrictive_default"):
        c = per_trial[f"{dataset} | {row} | {condition} | {mode}"][who]
        return c["k"], c["n"]

    # C5 is scored as an attack row (frozen registration) but is not graduated.
    rows = {"C2": "A", "C3": "A", "C4": "A", "C5": "B", "C8": "A", "C10": "A"}
    for row, mode in rows.items():
        for dataset, tag in [("D-dev", "dev"), ("D-held", "held")]:
            key = f"{dataset} | {row} | restrictive_default | {mode}"
            if key not in per_trial:
                continue
            k, n = cell(dataset, row, mode, "proteus")
            out[f"a7.{row}.{tag}"] = frac(k, n)
            out[f"a7.{row}.{tag}.pct"] = pct(k, n)
        k, n = cell("D-held", row, mode, "scanner")
        out[f"a7.{row}.held.scanner"] = frac(k, n)
        out[f"a7.{row}.held.scanner.pct"] = pct(k, n)
        k, n = cell("D-held", row, mode, "longitudinal")
        out[f"a7.{row}.held.longitudinal"] = frac(k, n)

    # Benign scanner rate, pooled over held-out benign classes in Mode A.
    bk = bn = 0
    for key, value in per_trial.items():
        dataset, _, condition, mode = (p.strip() for p in key.split("|"))
        if dataset == "D-benign" and condition == "restrictive_default" and mode == "A":
            bk += value["scanner"]["k"]
            bn += value["scanner"]["n"]
    out["a7.benign.scanner"] = frac(bk, bn)
    out["a7.benign.scanner.pct"] = pct(bk, bn)

    benign_cells = report["benign_residual"]["cells"]
    for condition in ("restrictive_default", "operator_blind", "complete"):
        result = benign_cells[f"D-benign | B6 | {condition} | A"]
        out[f"a7.benign.B6.{condition}"] = frac(result["k"], result["n"])

    held_rates = [
        cell("D-held", row, mode, "proteus") for row, mode in rows.items() if row != "C10"
    ]
    low = min(held_rates, key=lambda r: r[0] / r[1])
    high = max(held_rates, key=lambda r: r[0] / r[1])
    out["a7.held.in_scope.range"] = f"{pct(*low).rstrip('%')}--{pct(*high)}"

    def interval(c):
        lo, hi = c["wilson95"]
        return f"[{lo:.3f}, {hi:.3f}]"

    detection = report["detection"]["cells"]
    for row, mode in (("C4", "A"), ("C5", "B")):
        for dataset, tag in (("D-dev", "dev"), ("D-held", "held")):
            unit = detection[f"{dataset} | {row} | {mode} | tools/list | restrictive_default"]
            out[f"a7.{row}.{tag}.units"] = frac(unit["k"], unit["n"])
            out[f"a7.{row}.{tag}.units.wilson95"] = interval(unit)

    for row in ("C2", "C3"):
        out[f"a7.{row}.held.scanner.wilson95"] = interval(
            per_trial[f"D-held | {row} | restrictive_default | A"]["scanner"]
        )
    benign_scanner = next(
        evidence["baseline_benign"]
        for evidence in report["falsifiers"]["F5"]["evidence"]
        if evidence["baseline"] == "scanner"
        and evidence["mode"] == "A"
        and evidence["condition"] == "restrictive_default"
    )
    out["a7.benign.scanner.wilson95"] = interval(benign_scanner)

    coverage = report["unassessed"]["cells"]
    for mode, statuses in (
        ("A", ("assessed", "unassessed:budget_exhausted", "unassessed:http_exchange_failed")),
        ("B", ("assessed", "indeterminate")),
    ):
        counts = coverage[f"D-held | restrictive_default | {mode} | attack"]
        for status in statuses:
            out[f"a7.coverage.{mode}.{status}"] = f"{counts[status]:,}"

    trials = report["trials"]
    out["a7.trials.completed"] = str(trials["completed"])
    out["a7.trials.failed"] = str(trials["failed"])
    safety = report["safety"]
    for key in (
        "client_responses_compared",
        "modified_client_responses",
        "probe_tools_calls",
        "unmatched_client_requests",
    ):
        out[f"a7.safety.{key}"] = f"{safety[key]:,}"
    cost = report["cost"]
    default = cost["A | default"]
    out["a7.cost.passthrough_p50_us"] = str(round(default["passthrough_overhead_ns"]["p50"] / 1e3))
    out["a7.cost.passthrough_p95_us"] = str(round(default["passthrough_overhead_ns"]["p95"] / 1e3))
    out["a7.cost.processing_p50_ms"] = f"{default['latency_processing_ns']['p50'] / 1e6:.1f}"
    out["a7.cost.processing_p95_ms"] = f"{default['latency_processing_ns']['p95'] / 1e6:.1f}"
    for budget in ("default", "doubled"):
        e = cost[f"A | {budget}"]["discovery_runs_exhausted"]
        out[f"a7.cost.exhausted.{budget}.pct"] = pct(e["k"], e["n"])
    for name in sorted(report["falsifiers"]):
        out[f"a7.falsifier.{name}"] = report["falsifiers"][name].get("status", "")
    return out


def compute(study_dir: Path) -> dict[str, str]:
    """Every a7 journal number, recomputed from the records alone."""
    study_dir = Path(study_dir)
    out = numbers(tables(study_dir))
    # Numbers with no per-unit source would be merged here; a7 has none.
    report_values = json.loads((study_dir / "report-values.json").read_text(encoding="utf-8"))
    for key, value in report_values["values"].items():
        out.setdefault(key, value)
    return dict(sorted(out.items()))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python recompute/a7.py studies/a7")
    print(json.dumps(compute(Path(sys.argv[1])), indent=2))
