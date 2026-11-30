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

- **Measurements:** exact-copy rate (synthetic rows identical to a source row on non-key columns); distance to closest record, as the share of synthetic rows closer to the fitted rows than to held-out rows (about 0.5 is good); rare-category carry-over. No trained membership-inference attack.
- **Holdout:** generators are fitted on a seeded random 80% of each table's rows; the other 20% serve only the privacy audit.
- **Generation:** category labels seen in fewer than k = 5 source rows are dropped and the rest renormalized; k is recorded in the run config. A text column whose labels are all unique becomes random strings.
- **Values in the report:** aggregate charts only (binned histograms, category frequencies), with categories under 5 source rows grouped as "other". No rows. Logs never hold values. `THREAT_MODEL.md` is updated.
- **Gate:** risk is reported, never blocking. A warning shows when the exact-copy rate is above 0, the distance-to-closest-record share is above 0.6, or a rare category carries over.
- **Wording:** the report says these are risk measurements, not a privacy guarantee or proof of anonymity. Differential privacy is out of scope.
