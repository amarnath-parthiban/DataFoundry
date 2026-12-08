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
