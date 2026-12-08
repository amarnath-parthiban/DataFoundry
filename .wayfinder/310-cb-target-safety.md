---
id: "310"
title: Safety of testing a live target
labels: [wayfinder:grilling]
status: closed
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

## Resolution (2026-12-08)

The maintainer accepted these recommendations.

- **Request budget:** each run against a user's service stops at 1,000 requests or 5 minutes, whichever comes first (`--max-requests`, `--max-time` change them); the report says the run was cut short. The shipped sample service has no budget in the benchmark, so its timings stay comparable.
- **Rate limit:** at most 10 requests a second to a user's service by default (`--rate` changes it), through Schemathesis's own rate limit. The sample service has none.
- **Credentials for the target:** read only from an environment variable the user names (for example `--auth-header-env MY_TOKEN`), never from a command-line value, which ends up in shell history and process lists. `Authorization`, `Cookie`, `Set-Cookie` and any header the user lists are removed from stored reproductions, from Schemathesis's pytest and JUnit reports, and from logs; a test checks that no secret survives. Authentication and authorization checks are out of the MVP (ticket 303).
- **Threat model:** a ContractBreaker section in `docs/THREAT_MODEL.md` ("Testing a live target"):
  - the localhost check is made after name resolution: a name that resolves to an address that is not loopback is refused, and redirects are not followed, so neither DNS rebinding nor a redirect reaches another host;
  - the spec and every response are untrusted input: escaped in reports and capped in size (1 MB per stored body);
  - there is no LLM in the MVP (ticket 307), so a spec or response cannot carry instructions to one; this is revisited when an LLM comes in;
  - no POST, PUT, PATCH or DELETE reaches a user's service by default (rule 9);
  - credentials are filtered as above.
