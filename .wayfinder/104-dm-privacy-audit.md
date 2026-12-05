---
id: "104"
title: Privacy-risk audit
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: []
---

## Question

Statistical similarity does not prove privacy. What bounded privacy-risk measurements does Data Mirage report, and how does it avoid overstating them? Decide:

- Which measurements: exact copies of source rows, distance to closest record against a held-out part of the source, a simple membership-inference test, rare values carried over from the source.
- Whether generators are fitted on part of the source so the rest can serve as a holdout.
- Whether source or synthetic values may appear in the HTML report (histograms, top categories), given that Schema Archaeologist never shows, stores or logs a sample value.
- What a high risk does: block writing the dataset, warn, or only report.
- How the report words its limits, and whether differential privacy is in scope.

## Resolution

Grilled 2026-11-30.

- **Measurements:** exact-copy rate (synthetic rows identical to a source row on non-key columns); distance to closest record, as the share of synthetic rows closer to the fitted rows than to held-out rows (about 0.5 is good); rare-category carry-over. No trained membership-inference attack. Amended 2026-12-01: the exact-copy rate stays in the record. Two new measures sit beside it, and both are matched against the fitted rows only, on the same measured non-key columns. The rare-copy rate is the share of synthetic rows that equal a fitted row whose combination of values is held by fewer than k = 5 source rows. The natural rare-copy rate is the same share for the held-out rows. It is the rate that fresh rows from the source's own distribution score. The record also keeps each table's held-out row count. The plain rate counted copies that no generator can avoid. A one-column table with five labels copies every row, and so do two low-cardinality columns. On Northwind with seed 0, shuffling each column independently, which cannot copy a row, scored about the same rates as the copula. Shuffle against copula: `suppliers` 1.0 and 1.0, `us_states` 1.0 and 1.0, `order_details` 0.343 and 0.339, and `customers` 0.227 and 0.220. A copy of a combination that five or more source rows share does not single out a record, by the same k the rare-label rule uses. Amended 2026-12-03 (issue #59): a distance-based membership-inference test sits beside the distance share. It is not trained. It scores the share's sampled fitted and held-out rows by their distance to the nearest generated row, 0 when any generated row equals them, and reports the AUC with a 95% bootstrap interval. It is reported only; whether it becomes a warning or a bar is decided later.
- **Holdout:** generators are fitted on a seeded random 80% of each table's rows; the other 20% serve only the privacy audit.
- **Generation:** category labels seen in fewer than k = 5 source rows are dropped and the rest renormalized; k is recorded in the run config. A text column whose labels are all unique becomes random strings (amended 2026-12-03 by [issue #61](https://github.com/amarnath-parthiban/DataFoundry/issues/61): built-in values of its Text class, see [ticket 101](101-dm-mvp-scope.md); a phone or postal code shape is kept only when at least k fitted values share it).
- **Values in the report:** aggregate charts only (binned histograms, category frequencies), with categories under 5 source rows grouped as "other". No rows. Logs never hold values. `THREAT_MODEL.md` is updated.
- **Gate:** risk is reported, never blocking. A warning shows when the exact-copy rate is above 0, the distance-to-closest-record share is above 0.6, or a rare category carries over. Amended 2026-12-01: an exact-copy warning shows when the rare-copy rate is above the upper end of the 95% Wilson score interval of the natural rare-copy rate, over the held-out rows. Wilson is used, not plus-two-standard-errors, because a natural rate of 0 has a standard error of 0, and any copy would then warn. The distance-to-closest-record share warns above 0.6 only when the table has at least 100 held-out rows. Below that, the record shows the share and marks it "too few held-out rows", and no warning shows. With fewer rows the share is noise: over ten seeds, Northwind's `employees`, with 1 held-out row, ranged from 0.11 to 1.0, and `suppliers`, with 5, from 0 to 0.74. At 100 rows, a fair generator's spread is about 0.05, which puts 0.6 two standard deviations above 0.5. The rare-category warning is unchanged. Amended 2026-12-05 (issue #51): the exact-copy warning also needs a minimum of held-out rows, set by its own rule and separate from the distance share's 100. The minimum is the smallest held-out row count at which the 95% Wilson upper bound of a natural rare-copy rate of 0 is below a tolerance of 0.03. That bound is 1.96² / (n + 1.96²), which is 0.03005 at 124 rows and 0.02982 at 125, so the minimum is 125 held-out rows. Below it, the record keeps the rates and the bound, the page marks the rare-copy rate "too few held-out rows", and no warning shows. The reason: on a small table the bound is wide, yet chance alone still crosses it, so the warning measured the table's size, not copying. AdventureWorks' `production.productmodelillustration` has 1 held-out row and a bound of 0.79, and in one seed 6 of its 7 synthetic rows copied a rare date, a rate of 0.86. Northwind's `customers`, with 18 held-out rows, was over its bound in 4 of 10 seeds. The minimum follows from the tolerance and the bound alone, not from those numbers. `sales.currencyrate`, with 2,706 held-out rows, stays judged. The cost: copying in a table with fewer than 125 held-out rows, about 625 rows at the default 20% holdout, goes unflagged. `THREAT_MODEL.md` says so.
- **Wording:** the report says these are risk measurements, not a privacy guarantee or proof of anonymity. Differential privacy is out of scope.
