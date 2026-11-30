---
id: "106"
title: Data Mirage evaluation suite
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: ["101", "103", "104", "105"]
---

## Question

CLAUDE.md rule 6 requires an evaluation suite for every AI-dependent feature: a versioned dataset, an expected outcome, a success criterion, model and config versions, latency and failure classification. Data Mirage calls no LLM, but its generators are fitted statistical models. Decide:

- Which datasets: Schema Archaeologist's five benchmarks, a subset, or purpose-built ones with planted correlations and known cardinalities.
- The pass bar: which fidelity metrics at which thresholds, which privacy measurements at which thresholds, and whether the generator must beat a baseline.
- Seeds and repeats, so results show variance.
- What runs in CI and what runs under `pytest -m benchmark`; a latency target; the failure classes.
- Whether there is a sealed holdout, as CTU Financial is for Schema Archaeologist.

## Resolution

Grilled 2026-11-30.

- **Datasets:** Schema Archaeologist's five benchmarks (Chinook, TPC-H, Northwind, Pagila, AdventureWorks), generated from their SQLite copies with declared structure. No purpose-built planted datasets in the MVP.
- **Pass bar, per database:** zero orphans and zero Key violations; median column fidelity at least 0.85; median pair fidelity at least 0.90; the copula beats the independent-marginals baseline on median pair fidelity; exact-copy rate 0; distance-to-closest-record share at most 0.6. The thresholds are versioned in the evaluation config. A missed threshold is reported as missed, not tuned away.
- **Seeds:** three seeds, reported as mean and spread.
- **Where it runs:** CI runs Chinook and Northwind with one seed; `pytest -m benchmark` runs all five with three seeds.
- **Latency:** recorded per database; target under 60 s for Pagila with one seed.
- **Failure classes:** unsupported type, integrity violation, fidelity below the bar, privacy warning.
- **Holdout:** none. The thresholds are not fitted to the benchmarks, so CTU Financial stays Schema Archaeologist's alone.
