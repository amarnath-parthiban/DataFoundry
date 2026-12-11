---
id: "406"
title: Validation passes, permissions and approval
labels: [wayfinder:grilling]
status: open
assignee:
parent: "400"
blocked_by: ["403"]
---

## Question

What must a workflow pass before it runs, and who may let it run? Decide:

- The static passes, in order: well-formed IR, types against the source's snapshot, semantic checks (an aggregate with no grouping key, a join that would multiply rows, a filter that can never be true), and the permission check.
- The permission model: what a workflow may read and write, per source and per operation; where permissions are declared (a file, the app database); and the default (read-only, rule 9).
- Approval: which plans need a person's yes (every write or export, any plan from the LLM, plans over a size), how the plan is shown first, and how the yes is recorded so a run can show who approved it.
- What a refusal looks like: a named rule, the operation it stops, and no partial run.
- What `docs/THREAT_MODEL.md` adds: a workflow written by a model or by someone else, an approval obtained by a misleading plan, and exports that leave the machine.

Needs the maintainer's decision: the permission model and when approval is needed.
