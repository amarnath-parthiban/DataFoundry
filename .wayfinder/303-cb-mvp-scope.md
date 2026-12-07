---
id: "303"
title: ContractBreaker MVP scope
labels: [wayfinder:grilling]
status: open
assignee:
parent: "300"
blocked_by: ["301", "302"]
---

## Question

What does the ContractBreaker MVP test, and against what? Fit it to a budget the maintainer sets (the brief's Phase 3 was two weeks; the earlier modules took 50–130 hours). Decide:

- API contracts, data contracts or both in the MVP. The brief splits them into two domains.
- The targets: only a sample service DataFoundry ships with injected defects (as Pipeline Autopsy ships its simulated pipeline), a user's own service by URL, or both.
- Which defect classes are in (schema violations, unexpected status codes, type and boundary mutations, nullability, invariant failures, multi-request sequences) and which wait.
- What a result is: a failing check, one minimized reproducing request or sequence, or a ranked list. What counts as a defect versus an invalid expectation.
- Whether generating a regression test or a CI report (the brief's stretch) is in.

Needs the maintainer's decision: the budget, and API versus data scope.

## Maintainer's decisions (2026-12-06)

- **Budget:** about 60 hours for the MVP.
- **API contracts only.** Data contracts are out of the MVP: they overlap Schema Archaeologist's Findings, and ticket 304's data contract format is not needed until they come in.
- **Targets:** see [ticket 310](310-cb-target-safety.md).
- Still open, after the research of 301 and 302: the defect classes, what a result is, and whether a regression test or CI report is in.
