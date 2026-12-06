---
id: "304"
title: Contract formats and discovery
labels: [wayfinder:grilling]
status: open
assignee:
parent: "300"
blocked_by: ["301", "303"]
---

## Question

Where does a contract come from, and what does ContractBreaker call one? Decide:

- API contracts: which OpenAPI versions are read, whether Swagger 2, GraphQL or gRPC are out, and what happens to a spec that is incomplete or wrong. The brief's 'discover the contract experimentally' idea: whether observed behavior is only compared with the spec or also written down as a proposed contract.
- Data contracts: our own small format, the Open Data Contract Standard, or derived from Schema Archaeologist's snapshot and Claims (see ticket 306). Which checks exist (nullability, uniqueness, schema drift, referential integrity, distribution change).
- Whether contracts are versioned, immutable records (rule 10) and how a change to one is compared with the last.
- Glossary entries this needs (Contract, Check, Violation, TestRun), reusing existing terms where they fit.

Needs the maintainer's decision: the data contract format.
