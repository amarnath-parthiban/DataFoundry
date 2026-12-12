---
id: "219"
title: Investigating failures on Data Mirage copies (#84)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

Status: decided 2026-12-06 (see Resolution). Drafted 2026-12-06 from issue #84.

## Question

Should the simulated pipeline be able to run on a Data Mirage SyntheticDataset instead of Chinook, and through which seam?

## The problem

The simulator runs on Chinook. A demo on private data would need a synthetic copy, so that a failure investigation can be shown without the real tables. [Ticket 207](207-pa-reuse-modules.md) kept Data Mirage out of the MVP.

## What exists now

- The simulator takes Chinook from `schema_archaeologist.api` (`load_benchmark`, `prepare_benchmark`: the stripped SQLite copy), exports it as daily file batches and samples rows per batch for the healthy noise (`Chinook` class, `evaluation/simulator.py`). Its tables are named in `_SOURCE`, `_ROWS`, `_NULLED`, `_BROKEN`.
- Data Mirage's `api` exports `generate`, `get_dataset`, `GenerationConfig`, `SyntheticDataset`, `in_memory` and `connect`. `generate(..., out_format)` writes a relational SQLite copy, a Parquet folder or a PostgreSQL database, and keeps source row counts, so the simulator would still sample per batch.
- The import-linter contract forbids `pipeline_autopsy` from importing `data_mirage` at all (`pyproject.toml`, the contract with `source_modules = ["pipeline_autopsy"]`), and the reverse. Ticket 207 says "imports only `schema_archaeologist.api` and never `data_mirage`". Changing that needs an ADR amendment.
- Data Mirage's evaluation reports a rare-copy miss on AdventureWorks and Northwind seed 1, and Chinook is public, so Chinook gives a synthetic copy no privacy benefit; the demo value is the plumbing.
- The detectors depend on stable healthy baselines: row counts, null rates, and an orphan count whose healthy maximum is zero. A copula copy can change null rates and could add orphans if Data Mirage's foreign-key repair is imperfect. That is both a risk and a useful test.

## Options

### A. The simulator takes any SQLite file with Chinook's tables; no import

`autopsy simulate --source <path>` points at a SQLite database whose tables match. The user makes the copy with `datafoundry generate --out-format sqlite` first. No `data_mirage` import, no contract change.
- Cost: about 3-5 hours: a parameter, a table and column check with a clear error, tests, and the demo documented. Add a one-off run of the evaluation on a copy of Chinook for the finding "does AC@k hold on synthetic data".
- Risk: low. It couples through a file, which is already how the two modules would meet if an adapter was added later.

### B. Through `data_mirage.api`

Pipeline Autopsy accepts a SyntheticDataset id, calls `get_dataset` to find its location, and reads it. Needs a contract change for `data_mirage.api` only, an ADR amendment, and a decision on which output formats the simulator reads.
- Cost: about 10-14 hours. Risk: medium. It makes Pipeline Autopsy depend on a Data Mirage record that needs app state, and the dependency is for convenience only.

### C. Defer

Cost nothing, and the claim "a demo on private data" stays untested.

## Recommendation

A, followed by the evaluation run as a small report. It uses the existing modules in the way a user would, keeps the boundary contract, and the result is the interesting part: either detectors survive the copy (good evidence that the two modules compose) or they do not (a documented limit). Portfolio value: medium to high for the cost, because it is the one item that ties modules 2 and 3 together. It does not depend on any other ticket.

## Questions for the maintainer

1. A (file coupling, contract unchanged) or B (through `data_mirage.api`, contract and ADR amended)?
2. Should the evaluation on a Mirage copy become a committed report, or a one-off check noted in the ticket?
3. If the copy changes baseline orphan counts, do we adjust the detector or report it as a limit?
4. Is a PostgreSQL or Parquet copy needed, or only SQLite (Chinook's own format)?

## Resolution

Decided 2026-12-06: the maintainer accepted the Recommendation above as written.

- **Option A:** Pipeline Autopsy reads a Data Mirage SQLite copy as a file; the module boundary contract is unchanged. The evaluation on the copy is run and reported.
- Open before building: questions 2, 3 and 4.
- **Build order across tickets 214-220** (issues): #85, #84, #76, #82, #78, #75, #83.

- **Answered by the maintainer on 2026-12-11:** Q2, the evaluation on a copy is a one-off check with its numbers recorded here; a committed report waits for the next Pipeline Autopsy release. Q3, a changed baseline orphan count is reported as a limit; the detector is not tuned to the copy. Q4, SQLite only, Chinook's own format. No question is open.

- **One-off check, 2026-12-11 (issue #84):** `autopsy eval --source` on a Gaussian-copula copy of Chinook (`scripts/demo_mirage.py`, seed 0, scale 1; 9 of 9 Relationships inferred again), 126 development cases and 15 healthy controls. AC@1 1.00, AC@3 1.00, class accuracy 0.976, no misses, the same as on Chinook; earliest-anomaly baseline AC@1 0.86, blame symptom 0.22. **False-positive rate 0.27 (4 of 15 controls), over the bar's 0.10:** three controls of seed 1 flag `build_revenue_report` on `max Invoices` per country (observed 223-229, healthy median 205, spread 3) and one of seed 0 flags `ingest_invoice_lines` on its row count (1,924 against a median of 2,127, spread 36). The copy's daily batches vary more than its 7 healthy runs predict. No orphan count changed. Reported as a limit (Q3); the detectors are not tuned to the copy.
