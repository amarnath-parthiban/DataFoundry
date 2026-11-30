---
id: "107"
title: Data Mirage interface
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: ["101"]
---

## Question

How does a user drive Data Mirage and see its results? [Phase 1 interface](009-phase1-interface.md) chose a Typer CLI plus offline HTML reports for Schema Archaeologist. Decide:

- The CLI commands in the flat `datafoundry` app, their inputs (a DataSource, a snapshot, an AnalysisRun) and outputs.
- Where the synthetic data goes: Parquet files, a SQLite file, a PostgreSQL schema (writing to a database breaks the read-only default of CLAUDE.md rule 9), or several.
- The report: a static offline HTML page and JSON, like Schema Archaeologist's run report, and what it shows.
- The demo: which database and which commands.

## Resolution

Grilled 2026-11-30.

- **Commands** in the flat `datafoundry` app: `generate <run-id> [--seed N] [--out PATH]` writes the SQLite file, the SyntheticDataset record and the reports, and prints the dataset ID; `dataset report <dataset-id>` rewrites `dataset.json` and `dataset.html` from the stored record. No separate audit command: every `generate` measures fidelity and privacy.
- **Output:** one new SQLite file with the declared primary and foreign keys created. Parquet and PostgreSQL output are deferred; the source stays read-only.
- **Report:** offline HTML plus JSON. A header with source, AnalysisRun, seed, version, SHA-256 and the "not a privacy guarantee" notice; the Relationship graph with generation order; per-table row counts; per-column metrics for the copula and the baseline with aggregate histograms and category bars; pairwise correlation heatmaps (source, synthetic, difference); relational checks; a privacy section with warnings. Same page rules as Schema Archaeologist: CSP, no fetches, names inserted with `textContent`.
- **Demo:** Pagila. `analyze` it, `generate` from the run, then `snapshot` and `analyze` the synthetic SQLite to show the same Relationships come back; open the report.
