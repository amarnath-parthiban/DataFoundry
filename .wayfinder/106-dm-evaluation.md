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
- **Pass bar, per database:** zero orphans and zero Key violations; median column fidelity at least 0.85; median pair fidelity at least 0.90; the copula beats the independent-marginals baseline on median pair fidelity; exact-copy rate 0; distance-to-closest-record share at most 0.6. The thresholds are versioned in the evaluation config. A missed threshold is reported as missed, not tuned away. Amended 2026-12-01: the two privacy bars follow ticket 104's amended warnings, and the pass bar becomes version "2". "Exact-copy rate 0" becomes "no table's rare-copy rate above the 95% Wilson upper bound of its natural rare-copy rate". The distance-to-closest-record bar counts only tables with at least 100 held-out rows. The plain exact-copy rate and every table's share are still reported. This changes what is measured, not the thresholds: k = 5 comes from ticket 104, and the 95% level is fixed in advance. The investigation that led here used Northwind and Chinook, so the change is not independent of the benchmarks. Under it, over ten seeds, Chinook passes both privacy bars. Northwind's `customers` (`contact_title`, `region`, `country`; 18 held-out rows) still misses exact-copy in 4 of the 10 seeds. There the copula reproduces rare fitted combinations at 0.548 on average, against a natural rate of 0.394. Amended 2026-12-04 (issue #66): the record gives each distance-to-closest-record share its 95% Wilson interval over the compared rows, about ±0.02 at 2,000 rows. The bar still judges the share itself, not the interval, so pass bar version "2" is unchanged. A share within the interval of 0.6, such as AdventureWorks' 0.596 in seed 1 of the 0.1.0 release, is read as within sampling error. Whether to judge the bar on the interval is left to the version "3" amendment (issue #51). Amended 2026-12-05 (issue #51): the pass bar becomes version "3". The rare-copy bar counts only tables with at least 125 held-out rows. That is the minimum ticket 104's amendment of the same date sets for the warning: the smallest held-out row count at which the 95% Wilson upper bound of a natural rare-copy rate of 0 is below 0.03. It is a separate rule from the distance share's 100. The other tables keep their rates in the record, marked "too few held-out rows", and each run reports every table's largest excess beside the judged one. The reason is ticket 104's: below the minimum, the bar measured chance, not copying. Two of the three causes of the 0.1.0 release's misses were small tables: `production.productmodelillustration` in AdventureWorks (1 held-out row) and `customers` in Northwind (18). `sales.currencyrate` (2,706 held-out rows) stays judged. Nothing else changes: the thresholds, k = 5 and the 95% level stay, and the distance-to-closest-record bar still judges the share itself, not its interval. Version "2" stays computable. The first release under version "3" reports version "2"'s verdict beside it on the same runs, once; later releases report version "3" only. As with version "2", the cases that led here come from the benchmarks, so the change is not independent of them.
- **Seeds:** three seeds, reported as mean and spread.
- **Where it runs:** CI runs Chinook and Northwind with one seed; `pytest -m benchmark` runs all five with three seeds.
- **Latency:** recorded per database; target under 60 s for Pagila with one seed.
- **Failure classes:** unsupported type, integrity violation, fidelity below the bar, privacy warning.
- **Holdout:** none. The thresholds are not fitted to the benchmarks, so CTU Financial stays Schema Archaeologist's alone.
