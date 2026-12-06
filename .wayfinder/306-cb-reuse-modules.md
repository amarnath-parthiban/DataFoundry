---
id: "306"
title: Reusing Schema Archaeologist and Data Mirage
labels: [wayfinder:grilling]
status: open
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
