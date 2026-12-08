---
id: "306"
title: Reusing Schema Archaeologist and Data Mirage
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "300"
blocked_by: ["303"]
---

## Question

What does ContractBreaker take from the first two modules, through their `api` only? Decide:

- Whether a Schema Archaeologist snapshot and its Keys, Relationships and Findings become data-contract checks (a declared or accepted Key becomes a uniqueness check, a Relationship an integrity check), and whether a Verdict decides which Claims become checks.
- Whether Data Mirage's SyntheticDataset seeds a target service or a database under test, so tests never touch real rows, and what the Privacy risk record means for that use.
- Whether a Schema Archaeologist re-analysis detects schema drift between two contract runs.
- Evidence and Findings: whether ContractBreaker reuses Schema Archaeologist's Finding and Evidence, defines its own as Pipeline Autopsy did ([Evidence and Findings across modules](205-pa-evidence-findings.md)), or shares code through `packages/` (only when two modules need the code itself).
- What, if anything, moves into `packages/`.

Needs the maintainer's decision if it would change either earlier module.

## Resolution (2026-12-08)

The maintainer accepted these recommendations. Neither earlier module changes.

- **Schema Archaeologist Claims as data-contract checks:** later, with data contracts (ticket 303). When they come in, only Accepted Keys and Relationships become checks, so a Verdict decides.
- **Data Mirage seeding a target:** not in the MVP. The sample service has its own fixed data, and a user's service gets safe methods only by default. Later, a SyntheticDataset is the disposable database ticket 310 allows for destructive methods.
- **Schema drift between runs:** later, with data contracts.
- **Evidence and Findings:** ContractBreaker defines its own, as Pipeline Autopsy did (ticket 205). A Violation's Evidence is its request or request sequence, the check's message and its replay outcome. It reuses the Verdict concept (accept or reject, separate from the record it judges, latest counts) in a table of its own.
- **`packages/`:** nothing moves; code is shared only when a second module needs it.
