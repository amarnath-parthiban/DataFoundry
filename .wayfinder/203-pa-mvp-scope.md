---
id: "203"
title: Pipeline Autopsy MVP scope
labels: [wayfinder:grilling]
status: open
assignee:
parent: "200"
blocked_by: ["201", "202"]
---

## Question

What does the Pipeline Autopsy MVP investigate, within 50–70 hours? Decide:

- Which pipelines: a simulated pipeline DataFoundry runs itself, external pipelines (Dagster or others), or both.
- Which failure classes it covers (for example late or missing input, row-count drop, schema change, orphaned keys, failed check, job error).
- What a root cause is: a job, an event, a data asset, or a pair of them.
- What the ranking outputs: how many candidates, with what confidence and Evidence.
- Whether recovery planning and verification are in the MVP.
