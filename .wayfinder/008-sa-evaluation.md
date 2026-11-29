---
id: "008"
title: Schema Archaeologist evaluation
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["004", "007"]
---

## Question

What metrics (for example precision and recall on inferred keys), datasets and pass bar define Schema Archaeologist as working? How is the evaluation suite versioned and run?

## Resolution

Grilled 2026-11-28. Inputs: [Ground-truth benchmark databases](004-benchmark-databases.md), [Schema Archaeologist MVP scope](007-sa-mvp-scope.md).

- **Unit of scoring:** a Relationship is a (child columns, parent columns) tuple. Column order matters, and a composite Relationship is one entry. A Key is a (data asset, column set) pair. Matching is exact: a Key with one extra column counts as wrong.
- **Metrics:** precision, recall and F1 for Keys and for Relationships, on the output after joint selection. Calibration is a reliability diagram, ECE (10 bins) and the Brier score, pooled across the leave-one-database-out folds. Every number is reported per database and pooled.
- **Pass bar:** all of the following must hold, pooled. If any misses, publish the real numbers anyway, but do not call the module done.
  - Relationship recall is at least 0.85.
  - Relationship precision is at least 0.80.
  - Key recall is at least 0.85.
  - ECE is at most 0.10.
  - Relationship F1 beats both baselines.
  - No database has a Relationship F1 below 0.60.
- **Baselines:** two baselines run in the same harness. Desbordante is only a test oracle for exact-inclusion candidate generation, not a reported baseline.
  - (a) Naming-convention: SchemaSpy-style matching of name and type against the Key.
  - (b) Containment-only: every candidate at containment of 0.9 or more, with no scoring.
- **Ablation:** drop one feature at a time, retrain, and report the change in Relationship F1 and in ECE. Embeddings stay out until after the MVP.
- **Undeclared-but-valid:** each database gets a hand-labelled `undeclared_but_valid` list, reviewed once and versioned with the ground truth, with a one-line justification per entry. A prediction on that list is neutral (neither a true positive nor a false positive) and is reported separately.
- **Dirty variants:** each database gets a seeded dirty variant, with orphan values injected at 1–5% into a recorded subset of FK columns. It measures Relationship recall under dirt, and the recall and precision of orphaned-values Findings against the injected set. One declared constraint per database is violated before the strip, to test the "declared Key or Relationship violated" Finding.
- **Sealed holdout:** CTU's Financial database (8 tables), dumped once and pinned by hash. It is never examined during development and is evaluated once, at release, as a separately reported number.
- **Engines:**
  - All five databases run on PostgreSQL.
  - SQLite runs on Chinook (native) and Northwind (converted).
  - Engine parity: the same database must give identical Keys and Relationships on both engines.
  - TPC-H accuracy uses DuckDB's `CALL dbgen(sf=0.01)`, and SF1 is used for latency only. All generated locally and never committed.
- **Run record (CLAUDE.md rule 6):** each evaluation run writes one JSON report. Reports are committed only for tagged releases. Each report holds:
  - The ground-truth and stripped-database hashes.
  - The algorithm version, model coefficients and config.
  - The metrics, and latency per database.
  - Every false positive and false negative, tagged with a failure class: coincidental overlap, naming mismatch, PK-to-PK, transitive, composite missed, dirty data, or unclassified.
- **How it runs:** one `uv run`-able CLI command, plus a pytest marker `benchmark` excluded from the default run. GitHub Actions runs Chinook, Northwind, Pagila and TPC-H SF0.01 against a PostgreSQL service container on every push to `main`. AdventureWorks, the SF1 latency run and the sealed holdout run locally or manually.
