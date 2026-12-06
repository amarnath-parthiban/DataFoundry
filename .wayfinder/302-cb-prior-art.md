---
id: "302"
title: Prior art for contract testing and defect-injection benchmarks
labels: [wayfinder:research]
status: open
assignee:
parent: "300"
blocked_by: []
---

## Question

How is API and data contract testing evaluated elsewhere, and what can ContractBreaker's benchmark borrow?

- Published evaluations of API fuzzers and property-based API testers (RESTler, EvoMaster, Schemathesis's own comparisons): what defects they count, on which sample services, and how detection is scored.
- Deliberately defective sample APIs that can be run locally at $0 (licence, size, Python 3.13 and Windows fit), and whether a hand-built service with injected defects is the more honest benchmark.
- Mutation testing and defect injection as a way to score a tester: operators, and how to avoid scoring the tool on defects it was built to find.
- Failure minimization (delta debugging, Hypothesis shrinking): what is known about shrinking multi-request sequences.
- The usual false-positive sources: undocumented but intended behavior, flaky targets, an invalid expectation.

Not a decision; tickets 303 and 308 use the findings.
