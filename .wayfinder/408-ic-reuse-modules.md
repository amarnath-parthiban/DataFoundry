---
id: "408"
title: Reuse of the earlier modules
labels: [wayfinder:grilling]
status: open
assignee:
parent: "400"
blocked_by: ["403"]
---

## Question

What does Intent Compiler take from Schema Archaeologist, Data Mirage, Pipeline Autopsy and ContractBreaker, through their `api` only? Decide:

- Schema Archaeologist: snapshots for column types, accepted Keys and Relationships to type joins and catch row-multiplying ones, table Roles, Findings as warnings in a plan. Whether only accepted claims count, or any selected claim.
- Data Mirage: a synthetic copy as the default place to try a workflow before it touches a real source.
- Pipeline Autopsy: whether a workflow run's events are ingested as a WorkflowRun it can investigate.
- ContractBreaker: anything at all, or nothing in the MVP.
- What moves into `packages/` because two modules need it, and what stays a dependency on another module's `api`.
