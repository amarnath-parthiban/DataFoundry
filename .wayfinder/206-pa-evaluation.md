---
id: "206"
title: Pipeline Autopsy evaluation suite
labels: [wayfinder:grilling]
status: open
assignee:
parent: "200"
blocked_by: ["202", "203"]
---

## Question

How is root-cause ranking evaluated (rule 6)? Decide:

- The benchmark: which failures are injected, into which pipelines, how many scenarios, and how ground truth is recorded and versioned.
- Metrics (for example top-1 and top-3 accuracy, false-positive rate, evidence coverage, latency) and the pass bar.
- Baselines to beat (for example "blame the last failing job" or "blame the earliest anomaly").
- Failure classes for misses, seeds, a sealed holdout or not, and what runs in CI.
