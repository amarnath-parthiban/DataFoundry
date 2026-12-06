---
id: "301"
title: Schemathesis, Hypothesis and data-contract tooling
labels: [wayfinder:research]
status: open
assignee:
parent: "300"
blocked_by: []
---

## Question

What do the tools ContractBreaker would wrap actually offer, and what does each cost to adopt?

- Schemathesis: current version and licence, Python 3.13 and Windows support, dependencies, how stable its Python API is across minor releases ([Tooling landscape check](002-tooling-landscape.md) says to pin it), which OpenAPI and Swagger versions it reads, what its stateful testing (links between operations) and its checks cover, and whether a run can be driven and its failures read back from Python rather than only through its CLI.
- Hypothesis: what is already in `uv.lock` (a dev dependency for the tests), how its shrinking and stateful machines can serve as the minimizer for a failing request or request sequence, and how its example database makes a failure reproducible.
- Data contracts: what Great Expectations, Soda Core, dbt tests and the Open Data Contract Standard offer, their licences and weight, and whether any is worth wrapping or the checks should be a small set of our own over DuckDB.
- Whether any of them can run offline against a target on localhost with no account or telemetry.

Not a decision; ticket 305 decides what to reuse.
