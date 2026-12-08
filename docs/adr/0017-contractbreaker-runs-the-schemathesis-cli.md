# 17. ContractBreaker runs the Schemathesis CLI behind an adapter

Date: 2026-12-08. Status: proposed; accepted when the module is built and its recorded-report test passes. Decided in [ticket 305](../../.wayfinder/305-cb-reuse-hypothesis-schemathesis.md) and [ticket 309](../../.wayfinder/309-cb-interface-persistence.md), from the research of [ticket 301](../research/301-contractbreaker-tooling.md).

## Context

ContractBreaker wraps Schemathesis and builds no engine of its own (rule 12). Schemathesis 4.35.0 offers two ways in:

- **The CLI (`st run`):** all four phases (examples, coverage, fuzzing, stateful) and response learning, which finds links between operations from responses. Reports as `json`, `har`, `junit` and `pytest`.
- **The Python API (`schema.parametrize()`, `schema.as_state_machine()`):** runs under pytest; "Python or pytest runs learn nothing" from responses, and the stateful phase needs a state machine of our own.

Since 4.0, Schemathesis's engine is not a public API, and minor releases change what a run does.

## Decision

- ContractBreaker's application layer defines a port: a spec location, a base URL, the allowed methods, a seed and budgets in; plain domain records out, one per failure. The domain never imports Schemathesis or Hypothesis (rule 8).
- The infrastructure adapter runs the pinned `st run` in a subprocess, deterministically (`--seed`, `--generation-deterministic`, `--workers 1`, `--generation-database none`), with the method, rate and time limits of ticket 310, and writes `--report json,har` into a temporary directory of its own. It parses those reports into the port's records and removes credentials and response bodies before anything is stored (ticket 309).
- Schemathesis's version is pinned exactly and recorded with every ContractRun. It is moved only on purpose, with ticket 308's benchmark run again.

## Consequences

- All four phases and response learning are available, and Schemathesis's internals stay out of DataFoundry's process.
- The report format can change between versions, so the parser is tested on a report recorded from the pinned version.
- Each run starts a process; its cost is part of ticket 308's run-time bar.
- Replacing Schemathesis, or moving to its Python API, changes only the adapter.

## Spike on the pinned version (2026-12-08)

Ticket 301 left open whether the `json` report carries each failure's request. On 4.35.0 it does not: it holds counts per failure type, the stop reason and the version. The `ndjson` report does: each `ScenarioFinished` event carries every case, its checks with their codes and messages, and each request and response, with stateful steps linked by `parent_id`. The adapter therefore writes `--report json,ndjson`, not `json,har`: `json` for the run's summary, `ndjson` for the failures. The parser test uses a recording made by `modules/contract_breaker/tests/fixtures/record_reports.py`.

Three more findings, each handled in the adapter:

- `--generation-deterministic` cannot be combined with `--generation-database`, and makes Schemathesis ignore `--seed`. The seed is still recorded with each ContractRun; ticket 308's three seeds give three identical runs until generation is made seeded rather than deterministic.
- With POST, PUT, PATCH and DELETE operations excluded, the coverage phase still sends those methods to the remaining paths to look for a 405. Against a user's service the adapter sets `phases.coverage.unexpected-methods = []`.
- Schemathesis already masks `Authorization` in its reports. ContractBreaker filters credentials itself as well, since that masking is not part of the decision.
