---
id: "303"
title: ContractBreaker MVP scope
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "300"
blocked_by: ["301", "302"]
---

## Question

What does the ContractBreaker MVP test, and against what? Fit it to a budget the maintainer sets (the brief's Phase 3 was two weeks; the earlier modules took 50–130 hours). Decide:

- API contracts, data contracts or both in the MVP. The brief splits them into two domains.
- The targets: only a sample service DataFoundry ships with injected defects (as Pipeline Autopsy ships its simulated pipeline), a user's own service by URL, or both.
- Which defect classes are in (schema violations, unexpected status codes, type and boundary mutations, nullability, invariant failures, multi-request sequences) and which wait.
- What a result is: a failing check, one minimized reproducing request or sequence, or a ranked list. What counts as a defect versus an invalid expectation.
- Whether generating a regression test or a CI report (the brief's stretch) is in.

Needs the maintainer's decision: the budget, and API versus data scope.

## Maintainer's decisions (2026-12-06)

- **Budget:** about 60 hours for the MVP.
- **API contracts only.** Data contracts are out of the MVP: they overlap Schema Archaeologist's Findings, and ticket 304's data contract format is not needed until they come in.
- **Targets:** see [ticket 310](310-cb-target-safety.md).
- Still open, after the research of 301 and 302: the defect classes, what a result is, and whether a regression test or CI report is in.

## Resolution (2026-12-07)

The maintainer accepted the recommendations of the research (`docs/research/301-contractbreaker-tooling.md`, `docs/research/302-contractbreaker-prior-art.md`).

- **Budget and scope:** about 60 hours; API contracts only (above).
- **Defect classes in the MVP**, the first five found by Schemathesis's default checks:
  1. a server error (`not_a_server_error`);
  2. a response body that breaks its schema: a wrong type, a missing required property, a null where none is allowed (`response_schema_conformance`);
  3. an undocumented status code or content type (`status_code_conformance`, `content_type_conformance`);
  4. invalid input accepted, from type, boundary, length and nullability mutations (`negative_data_rejection`), and valid input rejected (`positive_data_acceptance`);
  5. multi-request defects: a deleted resource still served (`use_after_free`) and a created resource that cannot be fetched (`ensure_resource_availability`); they need POST and DELETE, so they run only against the sample service (ticket 310);
  6. ContractBreaker's own checks: a GET changes nothing; a repeated PUT or DELETE has the same effect as one; and at most one invariant the user declares. These are what the module adds over plain Schemathesis, the baseline of ticket 308.
- **Later, not in the MVP:** authentication and authorization (`ignored_auth`, `object_level_authorization`), response time, security classes such as injection or mass assignment, GraphQL and gRPC, data contracts.
- **What a result is:** one record per distinct defect, keyed by the failing check and the operation (method and path template), deduplicated per check per operation. It holds one minimized reproduction (the request or request sequence, credentials filtered), the check's message, a replay outcome (it failed on k of 3 replays; fewer than 3 marks it flaky), the seed and the engine's version. It is not a ranked list. A result is called a defect only once a person's Verdict says the service, not the spec, is wrong. What of the response is kept is ticket 309's question.
- **Regression test and CI report: in**, taken from Schemathesis's own reports (`--report pytest`, `--report junit`) and kept with the run. ContractBreaker writes no test generator of its own.
  - **Built (2026-12-09):** each run keeps the pytest file and junit report in `contract_run_report` (migration `0009`); `contract report` writes them as `test_contract_run.py` and `junit.xml`. Both keep response bodies, the one exception to ticket 309. The pytest file names the run's base URL, so it passes only against a service at that address; a sample run's port is gone once the run ends.
