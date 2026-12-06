---
id: "309"
title: ContractBreaker interface and persistence
labels: [wayfinder:grilling]
status: open
assignee:
parent: "300"
blocked_by: ["304", "305", "306"]
---

## Question

What is the interface, and what does ContractBreaker store? Decide:

- The CLI commands under `datafoundry` (for example run, report, eval), the offline HTML and JSON report, and the demo (the brief's discover, minimize and report story).
- What is persisted (contracts, test runs, results with their reproducing requests) as immutable, trigger-protected tables in a new migration, which is applied only on request; and what is never stored (response bodies with values, credentials, tokens).
- Structured events and the traceable execution ID for a run (rule 5).
- Whether a FastAPI service waits ([Phase 1 interface](009-phase1-interface.md)).
- An ADR for any hard-to-reverse choice.

Needs the maintainer's decision: the migration and any ADR.
