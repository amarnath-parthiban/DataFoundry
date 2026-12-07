# Schemathesis, Hypothesis and data-contract tooling for ContractBreaker (ticket 301)

Research result, 2026-12-06, for issue #154. Nothing was installed and no code changed. The summary and the recommendation are in [ticket 301](../../.wayfinder/301-cb-tooling-state.md); tickets 303, 304 and 305 decide. Versions are those on PyPI on 2026-12-06.

## Question

Ticket 301 asks what the tools ContractBreaker would wrap offer and what each costs to adopt: Schemathesis's version, licence, Python 3.13 and Windows support, what it generates and checks out of the box, how a run is made deterministic and a failure replayed, its Python API against its CLI, and how it fits behind an adapter (rule 8). Data-contract tooling is noted only briefly, since the maintainer put data contracts out of the MVP on 2026-12-06 (ticket 303).

## Versions, licences and weight

| Tool | Latest version | Licence | Python | Notes |
|---|---|---|---|---|
| [Schemathesis](https://pypi.org/project/schemathesis/) | 4.35.0 (2026-12-04) | MIT | >= 3.11; classifiers 3.11 to 3.15 | CI tests every version from 3.11 to 3.15 on `ubuntu-24.04` and `windows-2022` ([build.yml](https://github.com/schemathesis/schemathesis/blob/master/.github/workflows/build.yml)) |
| [Hypothesis](https://pypi.org/project/hypothesis/) | 6.170.32 (2026-12-06) | MPL-2.0 | >= 3.11 | `uv.lock` holds 6.170.24 as a dev dependency; one core dependency (`sortedcontainers`) |

Schemathesis's core dependencies ([PyPI metadata](https://pypi.org/pypi/schemathesis/json)) are `anyio`, `click`, `harfile`, `hypothesis` (>= 6.130.12, < 7), `hypothesis-graphql`, `jsonschema-rs` (< 0.65), `pyrate-limiter`, `pytest` (>= 8.4, < 10), `pyyaml`, `requests`, `rich`, `tomli` (Python < 3.15), `typing-extensions` and `werkzeug`. Against `uv.lock` at `6bcaa86`:

- Already locked: `anyio`, `click`, `pyyaml`, `rich`, `typing-extensions`, and `hypothesis` (6.170.24) and `pytest` (9.2.0) inside Schemathesis's ranges. Hypothesis and pytest are dev dependencies today; with Schemathesis they become runtime dependencies of the module.
- New: `requests` (with its own dependencies), `werkzeug`, `jsonschema-rs` (a Rust extension; its README lists prebuilt wheels for Windows x64 and CPython 3.10 to 3.15), `harfile`, `hypothesis-graphql` (with `graphql-core`), `pyrate-limiter` and `tomli`.
- FastAPI 0.165.2 and uvicorn 0.55.0 are already locked for `apps/api` (#143). A sample service built on them needs no new dependency, and FastAPI publishes its OpenAPI document itself.

**Release behaviour.** Schemathesis releases often, and minor and patch releases change what a run does. From 4.30.0 to 4.35.0 ([changelog](https://github.com/schemathesis/schemathesis/blob/master/CHANGELOG.md)): redirects are followed only within the host (4.30.0); Python 3.10 was dropped (4.31.0); stateful scenarios stop repeating a start that feeds no later step (4.32.0); `call_and_validate()` and `validate_response()` raise `AssertionError`s (4.34.0); fuzzing stops an operation after 30 responses in a row with nothing new (4.35.0). Since 4.0, "The Schemathesis engine is not a public API anymore" ([migration guide](https://schemathesis.readthedocs.io/en/latest/migration/)). This confirms ticket 002: pin an exact version, record it with every run, and move it only on purpose, with the benchmark run again.

## What Schemathesis generates

- **Specifications** ([docs](https://schemathesis.readthedocs.io/en/stable/)): OpenAPI 2.0 (Swagger), 3.0, 3.1 and 3.2; GraphQL; gRPC unary methods.
- **Phases** ([data generation](https://schemathesis.readthedocs.io/en/stable/explanations/data-generation/)), all on by default and chosen with `--phases`:
  - `examples` sends the schema's `example`, `examples` and `default` values, filling gaps with generated data.
  - `coverage` enumerates boundary values of each constraint deterministically: for `minLength: 2, maxLength: 10` it sends lengths 1, 2, 3, 9, 10 and 11.
  - `fuzzing` draws random data from the constraints through Hypothesis, up to `--max-examples` (default 100) per operation.
  - `stateful` chains operations into sequences (below).
- **Modes** (`--mode positive|negative|all`, default `all`). Negative data comes from mutating the schema; the docs' examples are wrong types, values out of range, lengths outside `minLength` and `maxLength`, invalid enum values and missing required arguments (some given for GraphQL only).
- **Stateful testing** ([concepts](https://schemathesis.readthedocs.io/en/stable/explanations/stateful/), [guide](https://schemathesis.readthedocs.io/en/stable/guides/stateful-testing/)). Links between operations come from three sources, all combined: schema analysis that matches a producer (a `201` response's `id`) to a consumer (`GET /users/{userId}`); response learning during the other CLI phases (a `Location` header, or a same-host URL in a body); and OpenAPI `links`. From Python, `schema.as_state_machine()` gives a Hypothesis state machine with 100 scenarios (`max_examples`) of at most 6 calls (`stateful_step_count`) by default. The docs warn that this phase creates, updates and deletes data and should run "against a disposable environment".
- **Shrinking** is on by default (`--no-shrink` turns it off). Each attempt sends another request, so shrinking adds to the request count.

## What Schemathesis checks

Fifteen built-in checks ([reference](https://schemathesis.readthedocs.io/en/stable/reference/checks/)); all except `max_response_time` run by default, and `--checks`, `--exclude-checks` or `[checks.<name>]` in `schemathesis.toml` select them.

| Check | Fails when | Notes |
|---|---|---|
| `not_a_server_error` | a response is 5xx | any request |
| `status_code_conformance` | the status code is not documented | |
| `content_type_conformance` | the Content-Type is missing, malformed or undocumented | |
| `response_headers_conformance` | a required header is missing or does not match its schema | |
| `response_schema_conformance` | the body does not match its JSON Schema | |
| `negative_data_rejection` | an invalid request is accepted | negative mode |
| `positive_data_acceptance` | a valid request is rejected | positive mode |
| `missing_required_header` | a request without a required header is accepted | coverage phase |
| `unsupported_method` | an undeclared method does not get 405 | coverage phase |
| `allow_header_conformance` | OPTIONS's `Allow` header does not match the schema | coverage phase |
| `use_after_free` | a deleted resource is still served | stateful; needs DELETE |
| `ensure_resource_availability` | a created resource cannot be fetched | stateful; needs POST |
| `ignored_auth` | a protected operation accepts missing or invalid credentials | needs auth in the schema |
| `object_level_authorization` | one user reads another's objects | needs two users |
| `max_response_time` | a response is slower than the limit | off by default |

Failures carry codes such as ST101 (server error) and ST103 (undocumented status code) ([pytest tutorial](https://schemathesis.readthedocs.io/en/stable/tutorials/pytest/)). The `--report wfc` output maps them to [Web Fuzzing Commons](https://github.com/WebFuzzing/Commons) fault codes.

Nothing in the list checks HTTP method semantics ([RFC 9110 §9.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2): a GET changes no state; a repeated PUT or DELETE has the same effect as one) or a domain invariant across fields or responses. Those would be custom checks: a function decorated with `@schemathesis.check`, taking `(ctx, response, case)` and raising `AssertionError`, loaded in the CLI through the `SCHEMATHESIS_HOOKS` environment variable ([extending](https://schemathesis.readthedocs.io/en/stable/guides/extending/)). The check's `ctx.send(...)` can send a follow-up request, which an idempotency check needs. A check is an oracle over responses that Schemathesis generated, so writing one configures the engine rather than building one (rule 12).

## Determinism and replay

Options ([CLI reference](https://schemathesis.readthedocs.io/en/stable/reference/cli/)):

- `--seed` fixes the generated sequence; `--generation-deterministic` "eliminates random variation between tests"; `--workers` defaults to 1.
- `--generation-database` defaults to `.hypothesis/examples`; `none` and `:memory:` turn off the store of earlier failures, which otherwise makes a second run start from the first run's failures.
- `--max-examples`, `--max-time`, `--max-failures`, `--request-timeout` (default 10 s), `--rate-limit` (for example `100/m`), and `--include-method` / `--exclude-method` bound a run.
- Exit codes: 0 all checks passed, 1 a check failed, 2 bad options or a schema that did not load, 130 interrupted.

Limits on determinism:

- The fuzzing phase learns from responses, so one seed gives the same requests only if the target answers the same way. A deterministic sample service meets that; a user's service may not.
- Hypothesis's `derandomize` is stable only "until you update Hypothesis, Python, or the test function"; its example database "may be transparently dropped when upgrading"; and `@reproduce_failure` makes "no compatibility guarantees" across versions ([Hypothesis API reference](https://hypothesis.readthedocs.io/en/latest/reference/api.html)). A seed or a blob is therefore no lasting reproduction. The request (or the sequence of requests) itself is.

Replay ([crash reproduction](https://schemathesis.readthedocs.io/en/latest/guides/crash-reproduction/)):

- Every failure prints a `curl` command and an `st replay` id.
- `st run` writes each failing case to a crash file under `.schemathesis/<project>/cache/crashes/`. `cache.directory` in `schemathesis.toml` moves it; nothing turns it off. `st replay` re-sends the cases and reports which still fail. Files from an incompatible version are skipped.
- Header, query and cookie values with sensitive names (`Authorization`, `X-API-Key`) are stored as `[Filtered]` by default, but request and response bodies are stored as they were. The docs advise keeping `.schemathesis/` out of version control.
- `--report` writes `json` (the verdict, counts, failures and warnings as one document), `ndjson` (every engine event), `junit`, `har`, `vcr`, `wfc` (with a shell script of `curl` reproductions), `pytest` (a pytest file with one test per failure), `gitlab`, `allure` and `html`.

## Python API against the CLI

| | CLI (`st run`) | Python API ([reference](https://schemathesis.readthedocs.io/en/stable/reference/python/)) |
|---|---|---|
| Phases | all four, with response learning | `schema.parametrize()` runs examples, coverage and fuzzing under pytest; `schema.as_state_machine()` runs stateful; "Python or pytest runs learn nothing" from responses |
| Loading a target | URL or file | `schemathesis.openapi.from_url`, `from_path`, `from_dict`, and in-process `from_asgi` and `from_wsgi` |
| Results | exit code and the `--report` files | a `FailureGroup` exception per failing test; `Case.call_and_validate()` per case |
| Custom checks | `SCHEMATHESIS_HOOKS` | `@schemathesis.check`, or `checks=` on `call_and_validate()` |
| Stability | options and report formats are the interface | documented as the public API, but 4.34.0 changed `call_and_validate()`'s exceptions |

There is no public way to run the whole CLI engine from Python and read its events as objects: the engine stopped being public in 4.0.

## Offline use

Schemathesis 4.0 removed its Schemathesis.io options and its `auth` and `upload` commands, because the service was discontinued ([migration guide](https://schemathesis.readthedocs.io/en/latest/migration/)). The CLI reference documents no telemetry or upload option. Hypothesis needs no service or account. Both write state into the working directory (`.hypothesis/` and `.schemathesis/`), so an adapter should point both at a directory it owns for the run.

## How it fits behind an adapter

A sketch for ticket 305, not a decision:

- **Port.** ContractBreaker's application layer defines a port that takes a spec location, a base URL, the allowed methods, a seed and budgets, and returns plain domain records: one per failure, with the check, the operation, the minimized request or request sequence and the engine's version. The domain never imports Schemathesis or Hypothesis.
- **CLI adapter.** The infrastructure adapter runs the pinned `st run` in a subprocess with `--seed`, `--generation-deterministic`, `--workers 1`, `--generation-database none`, `--exclude-method` for POST, PUT, PATCH and DELETE unless the target is the shipped sample (ticket 310), `--rate-limit`, `--max-examples`, `--max-time` and `--report json,har` into a temporary directory of its own, with `cache.directory` pointed there too. It parses the reports into the port's records. This is the only route to all four phases and to response learning, and it keeps Schemathesis's internals out of our process. Its cost is a report format that can change between versions, so the parser needs a test on a recorded report from the pinned version.
- **Own checks.** ContractBreaker's checks live in a hooks module in the infrastructure layer, loaded through `SCHEMATHESIS_HOOKS`. It is the only code that imports `schemathesis`.
- **Alternative.** In-process use of the Python API (`from_asgi` for the sample, `from_url` for a localhost target, `as_strategy()` and `as_state_machine()` under our own Hypothesis settings) gives Python objects, not files, but loses response learning and depends on more of the API surface.
- **Not checked.** Whether the `json` report carries each failure's full request, or only the `har`, `vcr` and crash files do. A short spike against the pinned version settles it before ticket 305 closes.

## Bearing on ticket 303

A recommendation; ticket 303 decides.

- **Defect classes in the MVP**, each found by a default check against the shipped sample service:
  1. a server error (`not_a_server_error`);
  2. a response body that breaks its schema: a wrong type, a missing required property, a null where none is allowed (`response_schema_conformance`);
  3. an undocumented status code or content type (`status_code_conformance`, `content_type_conformance`);
  4. invalid input accepted, from type, boundary, length and nullability mutations (`negative_data_rejection`), and valid input rejected (`positive_data_acceptance`);
  5. multi-request defects: a deleted resource still served (`use_after_free`) and a created resource that cannot be fetched (`ensure_resource_availability`). These need POST and DELETE, so they run only against the sample (ticket 310).
  6. two or three of ContractBreaker's own checks, for what no built-in check covers: HTTP method semantics (a GET changes nothing; a repeated PUT or DELETE has the same effect) and, at most, one declared invariant. They are what the module can add over plain Schemathesis, which ticket 308 makes the baseline.
- **Later:** authentication and authorization (`ignored_auth`, `object_level_authorization`; credentials are still open in ticket 310), response time, security classes such as injection or mass assignment, GraphQL and gRPC, and data contracts.
- **Regression test and CI report:** Schemathesis already writes both (`--report pytest` gives one pytest test per failure; `--report junit`). Keeping its pytest file with the run costs little, if the pinned version's file replays the sample's defects. ContractBreaker should write no test generator of its own.

## Data-contract tooling (brief; out of the MVP)

| Tool | Version | Licence | Weight |
|---|---|---|---|
| [Great Expectations (GX Core)](https://pypi.org/project/great-expectations/) | 1.25.0 | Apache-2.0 | pandas, numpy, scipy and pydantic in its core; Python < 3.15 |
| [Soda Core](https://pypi.org/project/soda-core/) | 4.33.0 | PyPI metadata says "Proprietary", while the [repository README](https://github.com/sodadata/soda-core) calls the packages open source | depends on OpenTelemetry exporters; check the LICENSE file before any use |
| [dbt Core](https://github.com/dbt-labs/dbt-core) | not checked | Apache-2.0 | a transformation tool; its data tests (`unique`, `not_null`, `relationships`) need a dbt project |
| [Open Data Contract Standard](https://github.com/bitol-io/open-data-contract-standard) | v3.2.0 ([release](https://github.com/bitol-io/open-data-contract-standard/releases), 8 September 2026) | Apache-2.0 | a YAML format (Linux Foundation's Bitol project), not a runner |

When data contracts come in, the checks the brief lists (nullability, uniqueness, referential integrity) are what Schema Archaeologist's Keys and Relationships already state, and each is one query over DuckDB or the source. None of these tools is worth its weight for that; ODCS is a candidate format for ticket 304. Their telemetry was not checked.
