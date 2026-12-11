---
id: "410"
title: Interface and persistence
labels: [wayfinder:grilling]
status: open
assignee:
parent: "400"
blocked_by: ["404", "406", "407", "408"]
---

## Question

How is Intent Compiler used, and what does it keep? Decide:

- The CLI under `datafoundry` (for example compile, plan, approve, run, report, eval), and the demo script.
- The plan shown before execution (the brief's execution visualization): in the terminal, as an offline page with the shared report kit (ADR 0012), or both.
- What is persisted, append-only (rule 10): the request, the IR, the validation result, the plan, the approval, the run and its events; in which tables, in migration `0010`, applied only on request.
- What is never stored: rows read from a source, credentials, and a model's raw output beyond what the evaluation needs.
- Structured events and a trace ID per run (rule 5).
- Whether the local HTTP API (ticket 019) gets read-only endpoints, and whether approval can be given there.
- Whether a hard-to-reverse choice needs an ADR.

Needs the maintainer's decision: the migration and any ADR.
