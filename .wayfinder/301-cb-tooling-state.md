---
id: "301"
title: Schemathesis, Hypothesis and data-contract tooling
labels: [wayfinder:research]
status: closed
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

## Research result (2026-12-06)

Researched for issue #154; the write-up and sources are in [docs/research/301-contractbreaker-tooling.md](../docs/research/301-contractbreaker-tooling.md). Data contracts were looked at only briefly, since ticket 303 put them out of the MVP.

- **Versions:** Schemathesis 4.35.0 (2026-12-04, MIT, Python 3.11 to 3.15, tested on Windows in its CI) and Hypothesis 6.170.32 (MPL-2.0; 6.170.24 is locked). Schemathesis brings `requests`, `werkzeug`, `jsonschema-rs` (Rust wheels), `harfile`, `hypothesis-graphql`, `pyrate-limiter` and `tomli` as new packages, and makes Hypothesis and pytest runtime dependencies of the module. FastAPI is already locked, so a sample service needs nothing new.
- **Stability:** minor and patch releases change behaviour (for example 4.35.0 stops fuzzing an operation after 30 responses with nothing new), and since 4.0 the engine is not a public API. Pin an exact version, record it with every run, and run the benchmark again on each upgrade.
- **Generation:** OpenAPI 2.0 to 3.2; four phases (`examples`, deterministic boundary `coverage`, random `fuzzing`, `stateful`); positive and negative modes. Stateful links come from schema analysis, response learning (CLI only) and OpenAPI `links`. Failing cases are shrunk by default.
- **Checks:** 15 built in, 14 on by default: 5xx, undocumented status code or content type, headers, response schema, invalid input accepted, valid input rejected, use after delete, created resource missing, ignored auth, cross-user access. None checks HTTP method semantics (safe GET, idempotent PUT and DELETE) or domain invariants; those are custom `@schemathesis.check` functions loaded through `SCHEMATHESIS_HOOKS`, which configure the engine rather than replace it (rule 12).
- **Determinism and replay:** `--seed`, `--generation-deterministic`, `--workers 1` and `--generation-database none`. The same seed gives the same requests only if the target answers the same way, and Hypothesis's seeds, database and `@reproduce_failure` blobs do not survive an upgrade, so the lasting reproduction is the stored request itself. Each failure gets a `curl` command and a crash file for `st replay`. Crash files filter sensitive headers, query values and cookies, but keep request and response bodies, so they stay in a temporary directory the adapter owns and are never stored as they are.
- **Python API against CLI:** only the CLI runs all four phases with response learning, and writes `json`, `ndjson`, `junit`, `har`, `vcr`, `wfc`, `pytest` and `html` reports with exit codes 0, 1 and 2. The Python API (`from_url`, `from_asgi`, `parametrize()`, `as_state_machine()`, `call_and_validate()`) runs per test, without response learning.
- **Adapter (for 305):** a port in the application layer returning plain records; an infrastructure adapter that runs the pinned `st run` in a subprocess with the options above, `--exclude-method` for unsafe methods unless the target is the sample, and reports in its own temporary directory, then parses them; ContractBreaker's checks in one hooks module, the only code that imports `schemathesis`. Whether the `json` report carries each failure's full request needs a short spike against the pinned version.
- **Offline:** Schemathesis.io and its options were removed in 4.0; no telemetry option is documented; neither tool needs an account. Both write state into the working directory unless pointed elsewhere.
- **Data contracts (out of the MVP):** GX Core 1.25.0 (Apache-2.0, heavy), Soda Core 4.33.0 (PyPI says "Proprietary"), dbt Core (needs a dbt project), ODCS v3.2.0 (a format). None is worth wrapping for the brief's checks, which Schema Archaeologist's Claims already state; ODCS is a format candidate for 304.
- **Recommendation for 303:** in the MVP, the defect classes the default checks find against the sample service: server errors; response bodies that break their schema; undocumented status codes and content types; invalid input accepted and valid input rejected; use after delete and created-but-missing (sample only, ticket 310); and two or three checks of ContractBreaker's own for HTTP method semantics and at most one invariant, which are what it can add over plain Schemathesis. Later: auth and authorization, response time, security classes, GraphQL and gRPC. The regression test and CI report come from Schemathesis's own `pytest` and `junit` reports, kept with the run; ContractBreaker writes no test generator.
