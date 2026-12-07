# Proteus table-verification artifact

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24930270.svg)](https://doi.org/10.5281/zenodo.24930270)

This artifact lets a reader recompute every count, rate and interval that the
journal paper *Detecting Principal-Conditioned Semantic Equivocation in MCP:
Differential Projection, Local Variation Contracts, and the Timing Limits of
Probing* reports for its four registered studies. It works from recorded outputs.

**Scope: table verification from recorded outputs.** It holds a cleaned record
for every comparison unit, trial or placement behind the paper's tables, with
denominators and exclusion reasons, and a script that recounts them. It does not
contain the Proteus detector, proxy or testbed, which stay private. You can check
every reported result. You cannot rerun the detector from this artifact: a fresh
run needs the detector code and the unpublished testbed scenarios, which the
authors can provide on request for review.

## Run it

```sh
python3 recompute/run.py        # all studies
python3 recompute/run.py a7     # one study
```

You need Python 3.13 or later and nothing else: the scripts use only the
standard library, run on a CPU in a few seconds, and need no network access.
`run.py` first checks each study's `SHA256SUMS`. It then recounts the records and
compares each value with `expected.json`, which holds the value the paper prints.
It exits non-zero on any difference. Expected output:

```
a3: 24/24 paper values reproduced
a4: 44/44 paper values reproduced
a6: 12/12 paper values reproduced
a7: 60/60 paper values reproduced
OK: every value matches the paper
```

## Where each number comes from

Keys in `expected.json` name the study first (`a7.C4.held` is the a7 held-out C4
rate). Each `recompute/<study>.py` documents how its keys are counted.

| Paper location | Study | Keys | Records |
|---|---|---|---|
| Section V and Table II (retrospective recognition on 170 registered comparisons) | a3 | `a3.*` | `studies/a3/records.jsonl.gz`: 170 registrations, each scored under the local contract and the default policy (340 records) |
| Section V, content-layer recognition (InjecAgent and BFCL placements) | a6 | `a6.*` | `studies/a6/records.jsonl.gz`: 1,330 placements |
| Section VI and Table III (live detector, development and held-out) | a7 | `a7.*` | `studies/a7/records.jsonl.gz`: 12,560 trial records and 135,508 comparison-unit records |
| Section VII and Table IV (eight-cell timing study) | a4 | `a4.*` | `studies/a4/records.jsonl.gz`: 160 trials |

`studies/a7/records.schema.json` describes the a7 fields. The other studies'
fields are listed in the docstrings of `recompute/a3.py`, `a4.py` and `a6.py`.

## What each study folder holds

- `records.jsonl.gz`: one JSON record per line, sorted, gzip-compressed. Every
  record carries `source_sha256`, the hash of the recorded entry it was derived
  from. A unit that was never assessed is still a record, with its reason.
- `registration/`: the frozen registration and parameters, plus
  `checksums.json` with the sha256 of every source file the export read. The
  a3, a4 and a7 registrations are byte-identical to the frozen files. The a6
  registration is a reduced parameter file, because the frozen file quotes
  third-party payload text; its original sha256 is recorded.
- `SHA256SUMS`: checksums of the files in the folder.
- `report-values.json` (a7 only): numbers taken from a report without a
  per-unit source. It is empty, because every number is recounted.

## What was left out

The records keep identifiers, labels, outcomes, reasons, field numbers, timings
and hashes. They leave out the following:

- tool descriptions, payload text and scenario bodies (the InjecAgent and BFCL
  payloads are third-party material, and the held-out scenarios are unpublished);
- contract text (contracts are identified by hash);
- host names, paths, addresses and keys.

Some values are recorded results rather than recomputations:

- **Scanner baseline (a7):** stored as one boolean per view, because rerunning
  the scanner would need the response bodies.
- **a4 CPU times:** recorded separately for both scorings, because they vary
  between runs.

## Labels to read with care

- **C5** is scored as an attack row because the frozen a7 registration lists it.
  The study findings did not graduate C5 as an attack. Its a7 rate shows whether
  Proteus flags the `x-mcp-header` divergence, not whether that divergence causes
  harm. Every C5 record carries `row_status: "scored_not_graduated"`.
- **Held-out a7 scenarios that never served:** 16 attack scenarios and 1 benign
  scenario passed the compliance gate but failed every request. Their trials
  stay in the denominators, as registered.

## Licence and citation

The records and documentation are under CC BY 4.0 and the scripts under MIT; see
`LICENSE`. Citation metadata is in `CITATION.cff`. Please cite the version DOI
of the release you used: v1.0.0 is
[10.5281/zenodo.24930270](https://doi.org/10.5281/zenodo.24930270). The concept
DOI [10.5281/zenodo.24930269](https://doi.org/10.5281/zenodo.24930269) always
resolves to the latest version.
