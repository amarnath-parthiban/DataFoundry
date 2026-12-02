---
id: "210"
title: Anomaly detection and root-cause ranking
labels: [wayfinder:grilling]
status: open
assignee:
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
