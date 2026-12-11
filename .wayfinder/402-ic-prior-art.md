---
id: "402"
title: Prior art for natural language to workflows, and how it is evaluated
labels: [wayfinder:research]
status: open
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
