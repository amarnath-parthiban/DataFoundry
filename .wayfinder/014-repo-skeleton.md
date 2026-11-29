---
id: "014"
title: Repo skeleton, packaging layout and CI
labels: [wayfinder:grilling]
status: open
assignee:
parent: "000"
blocked_by: ["012", "013"]
---

## Question

What does the repository look like on the first Phase 1 commit? Decide:

- The uv workspace members, distribution and import names, and src layout.
- Where Alembic migrations, `docker compose` files, benchmark dumps and ground-truth JSON, scoring model artifacts and vendored Cytoscape.js live.
- The CI jobs in GitHub Actions: lint, type check, tests, the `benchmark` marker run from [Schema Archaeologist evaluation](008-sa-evaluation.md), and the scheduled mutmut job from [Phase 1 stack and dev environment](006-phase1-stack.md).
- Which planned docs (CLAUDE.md "Planned docs") must exist before the first line of code, and which are written as the code lands.

Inputs: [Module boundaries and shared packages](012-module-boundaries.md), [Structured events and execution IDs in Phase 1](013-events-and-execution-ids.md).
