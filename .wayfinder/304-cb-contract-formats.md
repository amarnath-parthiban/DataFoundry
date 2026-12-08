---
id: "304"
title: Contract formats and discovery
labels: [wayfinder:grilling]
status: closed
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

## Resolution (2026-12-08)

The maintainer accepted these recommendations.

- **Specs read:** OpenAPI 3.0 and 3.1, from a file or a localhost URL. Swagger 2.0, OpenAPI 3.2, GraphQL and gRPC are out of the MVP: Schemathesis reads them, but each needs its own fixtures and benchmark cases. A spec that does not parse is refused with Schemathesis's error. An incomplete spec runs, and the report lists its gaps as warnings (an operation with no response schema, a response with no content type).
- **Discovering the contract experimentally:** behaviour is only compared with the spec. No proposed contract is written; that would be the LLM's job (ticket 307), which is out of the MVP.
- **Contracts are records:** each run stores the spec it tested as an immutable Contract, identified by its SHA-256 hash (rule 10), so a result always names the exact contract. Comparing two versions of a spec is later: Schemathesis has no spec diff, and it is outside ticket 303's defect classes.
- **Data contract format:** not decided; data contracts are out of the MVP (ticket 303). When they come in, the Open Data Contract Standard is the default to weigh first, ahead of a format of our own (rule 12).
- **Glossary:** Contract, ContractRun, ContractCheck and Violation, added to `GLOSSARY.md`. Evidence and Verdict keep their shared meaning.
