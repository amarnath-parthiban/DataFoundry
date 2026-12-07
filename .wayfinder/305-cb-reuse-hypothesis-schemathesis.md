---
id: "305"
title: Reusing Hypothesis and Schemathesis
labels: [wayfinder:grilling]
status: open
assignee:
parent: "300"
blocked_by: ["301", "303"]
---

## Question

How much of the testing engine is wrapped, and where is the seam? CLAUDE.md and rule 12 say ContractBreaker wraps Hypothesis and Schemathesis and builds no fuzzing engine. Decide:

- Which dependencies are added (Schemathesis, an HTTP client, a spec parser) and their pins; each needs the maintainer's OK before it is installed. Whether Schemathesis is a core dependency or an optional extra, as SDV is ([The SDV question](105-dm-sdv.md)).
- The adapter port that keeps them replaceable (rule 8), and what the domain layer sees (it must not import them).
- Which mutations and checks come from Schemathesis, which from Hypothesis strategies, and which are DataFoundry's own deterministic operators. Where the line is between configuring an engine and writing one.
- How a failure is minimized and replayed: Hypothesis shrinking, a stored request, a seed.
- How the run stays deterministic enough to evaluate (seeds, derandomized mode, a pinned version recorded with each run).

Needs the maintainer's decision: new dependencies and the core-or-extra choice.

## Maintainer's decisions (2026-12-06)

- **Schemathesis is a core dependency of ContractBreaker**, not an optional extra: it is MIT-licensed, unlike SDV, and the module is built on it. Its version is pinned and recorded with each run. It is added only when the module is built; any further dependency still needs the maintainer's OK.
