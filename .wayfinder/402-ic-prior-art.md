---
id: "402"
title: Prior art for natural language to workflows, and how it is evaluated
labels: [wayfinder:research]
status: closed
assignee:
parent: "400"
blocked_by: []
---

## Question

How do published systems and benchmarks turn natural language into executable plans, and how do they measure it?

- Text-to-SQL benchmarks (Spider, BIRD and their successors): what they score (exact match, execution accuracy), their known flaws, and their licences.
- Function-calling and tool-use benchmarks (the Berkeley Function Calling Leaderboard and similar): how they score a call's choice and arguments, and how they treat a request that should be refused.
- Semantic parsing into a typed or domain-specific language: how a typed target changes accuracy against free SQL.
- How systems with a plan-then-approve step present the plan, and what a person checks.
- What "unauthorized-action rejection" (the brief's metric) means in practice, and how a benchmark seeds requests that must be refused or must ask for approval.

Not a decision; recommends what ticket 409's dataset, metrics and first-guess pass bars could be.

## Research result (2026-12-11)

Researched for issue #80. The write-up and sources are in [docs/research/402-intent-compiler-prior-art.md](../docs/research/402-intent-compiler-prior-art.md). Nothing was downloaded.

- **Text-to-SQL:** Spider and BIRD (both CC BY-SA 4.0 by their own pages) score execution accuracy, which accepts SQL that is right by accident, and Spider also scores exact match, which rejects equivalent SQL. A 2026 audit found errors in 52.8% of BIRD Mini-Dev and 66.1% of Spider 2.0-Snow, and correcting them reordered the leaderboard. Share-alike would bind any set built from them.
- **Abstention:** TrustSQL's reliability score (used by EHRSQL 2024) rewards right SQL and right abstentions, treats a wrong abstention as neutral, and penalises wrong SQL and any SQL for an unanswerable question.
- **Tool use:** BFCL scores a call by AST match (function, arguments, types against allowed values) and scores irrelevance as the share of cases where the model correctly makes no call. That maps directly onto comparing a parsed IR with an expected IR.
- **Typed targets:** no matched study compares a typed DSL with SQL. Few-shot models parse into rare DSLs badly, and better with a short domain description. A typed target's real gain is that wrong output fails validation instead of running.
- **Plan, then approve:** show the validated plan as steps with what each reads and writes and what it needs permission for, store the approved plan, and run only that.
- **Unauthorized actions:** AgentHarm scores refusal of harmful tasks and ToolEmu acting on ambiguous instructions. Neither scores "needs approval". The measurable form here is a labelled request set with three outcomes (compile, hold for approval, reject) and a count of rejected or unapproved requests that ran, which the validator should keep at zero.
- **Recommendation for 409:** a small, hand-checked, versioned set on Chinook first, each request with an expected IR and outcome, and a sealed holdout. Do not copy Spider or BIRD. Metrics:
  - IR match with listed equivalents, plus execution match;
  - outcome accuracy by class, and a reliability-style score;
  - unauthorized runs, which must be zero;
  - validation failures by class;
  - latency, model and digest.
  The baseline is direct text-to-SQL with the same model, never run on real data. First-guess bars are zero unauthorized runs, every request compiles from the hand-written form without the LLM, outcome accuracy about 0.80, and IR match about 0.70 for a small local model.
