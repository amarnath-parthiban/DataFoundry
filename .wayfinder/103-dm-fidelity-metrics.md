---
id: "103"
title: Fidelity metrics
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: ["101"]
---

## Question

How does Data Mirage measure how close the synthetic data is to the source? Decide:

- Per-column metrics: for example the Kolmogorov–Smirnov statistic for numeric and date columns, total variation distance for categorical columns, and the difference in null rates.
- Pairwise metrics: for example the difference in correlation between column pairs, and contingency similarity for categorical pairs.
- Relational metrics: orphaned values, Key uniqueness, and how close the children-per-parent distribution is.
- Aggregation: one overall score, or a table of named metrics; and whether any metric has a pass threshold in the product (as opposed to the evaluation suite).
- Whether every run is compared with a naive baseline generator.

## Resolution

Grilled 2026-11-30. Every metric is in [0, 1], where 1 is identical.

- **Columns:** 1 − KS statistic for numeric and date columns; 1 − total variation distance for categorical columns; null-rate difference.
- **Pairs:** 1 − |Δ Spearman correlation| / 2 for numeric pairs; contingency similarity for categorical pairs.
- **Relational:** orphan count and Key uniqueness violations, both of which must be 0; 1 − KS on children-per-parent. Amended 2026-12-03 (issue 55): also cross pairs, each parent column against each child column of its kind over the child rows joined to their parent through a Relationship, scored as pairs are. Reported beside the baseline; not a bar until measured. Amended 2026-12-05 ([issue #53](https://github.com/amarnath-parthiban/DataFoundry/issues/53)): also uniqueness preservation, over the modelled columns that [ticket 101](101-dm-mvp-scope.md) generates as unique: whether the copy keeps each one unique, and the share it keeps. Reported beside the baseline; not a bar.
- **Aggregation:** a table of named metrics, no single overall score. The product sets no pass threshold except zero orphans and zero Key violations; a non-zero count is a bug and fails the run. Fidelity pass bars belong to the [evaluation suite](106-dm-evaluation.md).
- **Baseline:** every run also fits the independent-marginals baseline and shows its metrics beside the copula's. The baseline's rows are not written out.
