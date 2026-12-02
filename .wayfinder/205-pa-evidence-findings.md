---
id: "205"
title: Evidence and Findings across modules
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["203"]
---

## Question

How do Pipeline Autopsy's root-cause candidates carry Evidence? Schema Archaeologist's `Finding` has four fixed kinds and its `Evidence` holds model features, contributions, rivals and observations. Decide:

- Reuse those classes through `schema_archaeologist.api`, promote a shared shape to `packages/`, or give Pipeline Autopsy its own.
- Whether a root-cause candidate is a Finding, a Claim, or a new term, and how rival candidates are recorded.
- Whether Verdicts apply to root-cause candidates.

## Resolution

Grilled 2026-12-02.

- **No shared code:** Pipeline Autopsy defines its own Evidence and Suspect classes in its own domain. Nothing is imported from `schema_archaeologist.api` for this, and nothing moves to `packages/`. Schema Archaeologist's `Evidence` (model features, contributions, rivals) and fixed `Finding` kinds don't fit. The vocabulary is shared; the code is not (ticket 012).
- **Suspect:** a job run or lineage dataset an Investigation ranks as a possible root cause, with a failure class, a score and Evidence. Not a Claim. "Candidate" stays Schema Archaeologist's term.
- **Investigation:** one traceable ranking of one failed WorkflowRun against its healthy history, under a recorded algorithm version and config. Immutable; investigating again makes a new one.
- **Evidence:** a list of observations. Each gives a metric (such as row count or null rate), the observed value, the healthy runs' mean and spread, and the deviation, plus timing against upstream job runs and the upstream nodes' states. Each cites the ExecutionEvent ids it came from. Evidence that cites no event is invalid.
- **Losers:** every ranked Suspect is stored with its rank. There is no separate rival structure.
- **No Findings:** a node's anomaly is Evidence on a Suspect, not a Finding.
- **No Verdicts** on Suspects in the MVP; the benchmark's ground truth judges the ranking. Later: #82.
- `GLOSSARY.md` gains Investigation and Suspect, and Evidence now covers Suspects.
