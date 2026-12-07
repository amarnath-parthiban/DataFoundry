---
id: "310"
title: Safety of testing a live target
labels: [wayfinder:grilling]
status: open
assignee:
parent: "300"
blocked_by: ["303"]
---

## Question

ContractBreaker sends adversarial requests to a running service, which no earlier module did. How is that kept safe? Decide:

- Which targets are allowed: localhost and a shipped sample service only, or a URL the user names; whether a non-local target needs an explicit flag.
- Destructive methods (POST, PUT, PATCH, DELETE): off by default, a safe-methods-only mode, or a disposable database for the target (a Data Mirage copy, ticket 306). Rule 9: destructive actions need explicit authorization.
- Rate limits and request budgets, and how credentials for the target are passed and kept out of logs and stored records.
- What `docs/THREAT_MODEL.md` must add, including the risk that a spec or a response from the target carries instructions meant for the LLM.

Needs the maintainer's decision: which targets are allowed.

## Maintainer's decisions (2026-12-06)

- **Allowed targets:** a sample service that ships with ContractBreaker and has injected defects, and a service on localhost given by URL behind an explicit flag. Nothing else in the MVP.
- **Safe methods by default.** POST, PUT, PATCH and DELETE are sent only to the shipped sample service or to a disposable database, never by default to a user's service (rule 9).
- Still open: rate limits, request budgets, credentials for the target, and the threat model's additions.
