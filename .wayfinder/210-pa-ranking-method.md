---
id: "210"
title: Anomaly detection and root-cause ranking
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["204", "205"]
---

## Question

How does an investigation detect anomalies against at least 5 healthy runs, and how does it turn them into a ranking of lineage nodes? Decide:

- The detector per failure class (for example n-sigma on row counts and null rates, a schema diff, an orphan check, a missing or late START), and its thresholds.
- How lineage direction and timing separate a root cause from a downstream symptom, including at a fan-in.
- How a node's score is computed from its own deviation, its upstream nodes' state and timing, and how ties break.
- What Evidence each candidate records, and how losing candidates are recorded.
- New dependencies (for example NetworkX), each needing the user's OK.

## Resolution

Grilled 2026-12-02.

- **Detectors**, one per failure class, against the healthy runs:
  - Late or missing input: a job run's START offset above the healthy spread, or an input lineage dataset absent or with a file-count drop.
  - Row-count drop: robust z (median and MAD) on `outputStatistics.rowCount`.
  - Schema change: an exact diff of the `schema` facet against the last healthy run.
  - Broken references: an orphan count in `dataQualityMetrics` above the healthy maximum.
  - Null or distribution shift: robust z on each column's null rate and distinct count.
  - Job error: a FAIL event with `errorMessage`.
  Robust z, because 5 healthy runs make a standard deviation fragile; ticket 205's "spread" is the MAD.
- **Cause versus symptom:** a node is explained when an anomalous node upstream of it along LineageEdges started deviating earlier. An explained node keeps its score times a discount of 0.2. At a fan-in, each anomalous branch keeps its own root, ordered by deviation size. A FAIL job whose inputs are anomalous is explained by them.
- **Score:** `min(|z| / 10, 1)`, or 1 for the binary detectors (schema diff, absent input, FAIL), times the discount if explained. Ties go to the earlier `eventTime`, then to the more upstream node.
- **Threshold:** a Suspect counts, both when shown and for ticket 206's false-positive rate, only at a score of at least 0.3 (robust z of 3). An Investigation with none reports "no anomaly found".
- **Hand-set:** thresholds, discount and cap are set by hand, never fitted, and recorded as the Investigation's config and algorithm version. Any adjustment uses the 3 benchmark seeds only, never the holdout.
- **Evidence** adds the detector that fired and an "explained by" list of node ids to ticket 205's observations.
- **Healthy runs** *(amended 2026-12-24, roadmap item S4.2, finding F-13)*: the latest 30 COMPLETE runs of the Workflow that started before the failed one. A run whose own Investigation has an accepted Suspect (the latest Verdict on it counts, ticket 217) is left out, and an earlier run takes its place. The window is hand-set. The window, the minimum, each run left out with its reason and Investigation, and the number of runs older than the window are stored in the Investigation's `results`, with no migration; Investigations from before this hold none and were compared with every earlier COMPLETE run. The ranking itself and algorithm version 2 do not change, and `autopsy eval` ranks its 7 simulated healthy runs in memory as before. Weekday patterns are not modelled.
- **No new dependency:** the graph uses `graphlib.TopologicalSorter` and plain dicts. No NetworkX.
