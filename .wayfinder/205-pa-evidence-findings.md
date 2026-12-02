---
id: "205"
title: Evidence and Findings across modules
labels: [wayfinder:grilling]
status: open
assignee:
parent: "200"
blocked_by: ["203"]
---

## Question

How do Pipeline Autopsy's root-cause candidates carry Evidence? Schema Archaeologist's `Finding` has four fixed kinds and its `Evidence` holds model features, contributions, rivals and observations. Decide:

- Reuse those classes through `schema_archaeologist.api`, promote a shared shape to `packages/`, or give Pipeline Autopsy its own.
- Whether a root-cause candidate is a Finding, a Claim, or a new term, and how rival candidates are recorded.
- Whether Verdicts apply to root-cause candidates.
