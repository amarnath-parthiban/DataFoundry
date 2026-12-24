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
- **Time:** *Added 2026-12-05 ([issue #62](https://github.com/amarnath-parthiban/DataFoundry/issues/62)).* Two measures, reported beside the baseline; neither is a bar in the product.
  - *Date order.* Each pair of modelled date columns, or of datetime columns, where the first is never after the second in any fitted source row where both have a value, over at least 2 such rows: two columns of one table, or a parent's column and a child's across a Relationship between two tables, over the child rows whose parent row is fitted too. The order is decided on fitted rows only, so held-out rows serve only the privacy audit ([ticket 104](104-dm-privacy-audit.md)). Each pair's *order-violation rate* is the share of the copy's rows with both values where the first is after the second; 0 is best.
  - *Seasonality.* Per modelled date or datetime column, 1 − total variation distance between the source's and the copy's shares per weekday, and the same per month, over all source rows as the column scores are. Datetimes count in UTC days.
  - *Issue 62's tolerance.* Within a table, every pair with at least 5 fitted gaps has a violation rate of 0 for the copula, because [ticket 101](101-dm-mvp-scope.md) generates them in order. A pair with fewer gaps is measured only. Every date column with at least 100 source rows scores at least 0.85 on weekday shares and on month shares, that is a total variation distance of at most 0.15. The weekday score is the looser one: a date is read between two source dates, so where the source skips weekends, as Northwind's do, the copy puts about one date in nine on a weekend. Measured on Chinook, TPC-H SF0.01, Northwind's SQLite copy and Pagila's dump read without a server; the runs on PostgreSQL are left to the maintainer. AdventureWorks is outside the issue's tolerance. It keeps every order it moves, but misses on 3 columns, which main's copula did not miss: `billofmaterials.enddate` on months (0.76 to 0.81), and the `modifieddate` of `productcosthistory` and `productlistpricehistory` on weekdays (0.81 to 0.85). See [EVALUATION_STRATEGY](../docs/EVALUATION_STRATEGY.md).
- **Aggregation:** a table of named metrics, no single overall score. The product sets no pass threshold except zero orphans and zero Key violations; a non-zero count is a bug and fails the run. Fidelity pass bars belong to the [evaluation suite](106-dm-evaluation.md).
- **Baseline:** every run also fits the independent-marginals baseline and shows its metrics beside the copula's. The baseline's rows are not written out. *Amended 2026-12-24 (roadmap item S3.6):* it stays the default, and `generate --no-baseline` leaves it out. The copy and every measurement of it are the same; `baseline_fidelity` is null in the record, and the page says so. `dataset eval` always measures it, since beating it is a bar (ticket 106).
