---
id: "407"
title: Deterministic execution and its safety
labels: [wayfinder:grilling]
status: open
assignee:
parent: "400"
blocked_by: ["403"]
---

## Question

How does an approved plan run? Decide:

- The runtime: each operation compiled to SQL the compiler builds (with sqlglot or by hand) and run on DuckDB, or operations run one by one in Python; never SQL or code taken from a model.
- Determinism: the same workflow on the same snapshot gives the same result, and how that is checked (ordering, floating-point aggregates, time).
- Isolation: read-only connections to sources, results written only to a folder or database the user named, and limits on rows, memory and time.
- What happens when the source changed since the plan was validated: refuse, or validate again.
- Failure handling: a failed operation stops the run, nothing partial is published, and the run records which operation failed and why.
- Whether a workflow run emits OpenLineage events, so Pipeline Autopsy can investigate it (the blueprint's lifecycle).
