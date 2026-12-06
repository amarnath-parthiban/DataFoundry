---
id: "100"
title: Data Mirage spec
labels: [wayfinder:map]
status: closed
---

## Destination

A build-ready spec for the Data Mirage MVP: what it generates, how it reads Schema Archaeologist's output, how it measures fidelity and privacy risk, how it is evaluated, its interface and what it persists. Coding can start with nothing left to decide.

## Notes

- Data Mirage is module 2 in [Module scope and order for 6 months](001-module-scope.md): about 70–90 hours, reusing Schema Archaeologist's profiling and relationship graph. The [foundation map](000-map.md) left its spec to this map.
- The original brief is in `docs/background/` (blueprint §4.2 and Phase 2, module brief §3). It is historical: the foundation map and this map override it.
- Already fixed by earlier decisions:
  - CLAUDE.md rule 2 (other modules only through documented interfaces), rule 6 (an evaluation suite for every AI-dependent feature), rule 10 (dataset versions are immutable) and rule 11 (works without an LLM).
  - A module imports another module's `api` only, enforced by import-linter; code moves into `packages/` only when two modules need the code itself ([Module boundaries and shared packages](012-module-boundaries.md)).
  - SDV is BSL 1.1, not open source, so it is optional, not core ([Tooling landscape check](002-tooling-landscape.md)).
  - Statistical similarity does not prove privacy.
- Facts that shape the questions (checked 2026-11-30 at `1fd6817`):
  - Schema Archaeologist's `ColumnProfile` holds statistics only (null and distinct counts, min, max, text lengths). Its `ProbeSession` port is "statistics only, never values", and no log or stored record holds a sample value ([Structured events and execution IDs](013-events-and-execution-ids.md)).
  - `schema_archaeologist.api` exports DataSources, snapshots (structure with declared Keys and Relationships), AnalysisRuns, Claims (inferred Keys and Relationships with confidence and Evidence) and Verdicts. It exports no value distributions and no way to read rows.
  - Sources are attached read-only by DuckDB inside Schema Archaeologist's infrastructure (`ATTACH ... READ_ONLY`, a temporary secret for the PostgreSQL password).
  - numpy and scipy are already in the lockfile (through scikit-learn); pyarrow, pandas, polars, Faker, SDV and synthcity are not. DuckDB writes Parquet and SQLite natively.
- Each grilling ticket is the user's decision. Record vocabulary in `GLOSSARY.md` and hard-to-reverse choices in `docs/adr/`.

## Decisions so far

- [Dataset versions and lineage](110-dm-dataset-versions.md) (after the MVP, #64): a DatasetVersion is a SyntheticDataset in a series the user names with `generate --series`; its parent is the series' latest when the record is stored; one source per series; two nullable columns in migration 0006, applied only on request; `dataset diff` prints lineage, config, rows, median Fidelity per metric family and the worst judged table's Privacy risk, as text.
- [Differentially private generator](109-dm-differential-privacy.md) (after the map, issue #60): an experimental `dp` generator behind the `Generator` port, epsilon per table; it covers the modelled columns' noisy value shares and rank correlations only; kept as an experiment ([ADR 0013](../docs/adr/0013-dp-generator-stays-an-experiment.md)).
- [Data Mirage persistence](108-dm-persistence.md): a SyntheticDataset record in a new immutable `synthetic_dataset` table (migration 0003, applied only on request); SQLite output with its SHA-256, never overwritten; fitted parameters never stored.
- [Data Mirage interface](107-dm-interface.md): `generate <run-id>` and `dataset report <id>`; one SQLite file with keys declared; offline HTML and JSON report with aggregate charts and a privacy section; Pagila round-trip demo.
- [Data Mirage evaluation suite](106-dm-evaluation.md): the five benchmarks; integrity, fidelity, baseline and privacy pass bars per database; three seeds; Chinook and Northwind in CI; Pagila under 60 s; no sealed holdout.
- [Privacy-risk audit](104-dm-privacy-audit.md): exact copies, distance to closest record against a 20% holdout, rare-category carry-over; labels under 5 rows dropped; aggregate charts only; warnings, never blocking; not a guarantee; no differential privacy.
- [Fidelity metrics](103-dm-fidelity-metrics.md): per-column, pairwise and relational metrics in [0, 1]; a table, no overall score; zero orphans and Key violations or the run fails; the baseline shown beside every run.
- [Reusing Schema Archaeologist](102-dm-reuse-schema-archaeologist.md): one AnalysisRun drives generation (declared plus inferred, minus rejected); read-only attach code promoted to `packages/source_access`; import contracts for the new module and package.
- [Data Mirage MVP scope and generators](101-dm-mvp-scope.md): relational over all base tables; Gaussian copula with an independent-marginals baseline; surrogate keys; source row counts; deterministic; no new dependencies.
- [The SDV question](105-dm-sdv.md): no SDV or synthcity in the MVP; a `Generator` port keeps the seam; the baseline is Data Mirage's own independent-marginals generator.

## Not yet specified

- Nothing left. Every ticket is closed; Data Mirage coding can start.

## Out of scope

- Specs for Pipeline Autopsy, ContractBreaker and Intent Compiler. Each gets its own map.
- Changes to Schema Archaeologist's inference, scoring or evaluation. Data Mirage only reads its output.
