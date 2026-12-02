# Research 201: OpenLineage and Dagster event formats

Ticket: `.wayfinder/201-pa-event-formats.md` (map 200, Pipeline Autopsy). All sources accessed 2026-12-02. Facts marked "measured" were run locally on Windows 10, CPython 3.13.17, with `uv pip install --dry-run` into a clean venv. Facts marked "inferred" are not stated by a source.

## Short answer

- OpenLineage carries run state, job, input and output datasets, and failure facets. It is enough for a failure investigator if the producer fills the facets, and the facets are optional.
- `openlineage-python` is cheap to adopt (17 packages, Apache-2.0, Python 3.13 and OS-independent) but is an emitter. It has no reader and no spec validation. Reading and validating events offline needs our own parsing, with the spec's JSON Schemas if we want validation.
- Marquez is a store, API and UI. It is not needed to read events and is out of MVP scope.
- Dagster does not emit OpenLineage natively. The integration is community-maintained and young. Dagster's own event log is richer for failures than what the integration exports, but is a different format.

## 1. OpenLineage spec

Current version: the project release is 1.55.0 (published 2026-10-30) and the docs say "spec version 1.55.0". The core schema `$id` is `https://openlineage.io/spec/2-0-2/OpenLineage.json`; each facet has its own version in its `$id`. Sources:
- https://api.github.com/repos/OpenLineage/OpenLineage/releases/latest
- https://raw.githubusercontent.com/OpenLineage/OpenLineage/main/spec/OpenLineage.json
- https://openlineage.io/docs/spec/object-model

### Event model
Three event kinds: `RunEvent` (runtime state), `JobEvent` and `DatasetEvent` (design-time metadata, no run). Source: https://openlineage.io/docs/spec/object-model

`RunEvent` per the core schema (https://raw.githubusercontent.com/OpenLineage/OpenLineage/main/spec/OpenLineage.json):
- Required: `eventTime`, `producer`, `schemaURL`, `run`, `job`. `eventType` is not in the required list (schema reading).
- `eventType` enum: `START`, `RUNNING`, `COMPLETE`, `ABORT`, `FAIL`, `OTHER`.
- `run`: required `runId` (UUID; client-generated, constant across the run), optional `facets`.
- `job`: required `namespace` and `name`, optional `facets`.
- `inputs[]` and `outputs[]`: optional. Each is a dataset with required `namespace` and `name`, `facets`, plus `inputFacets` or `outputFacets`.

Run cycle (https://openlineage.io/docs/spec/run-cycle):
- `COMPLETE`, `ABORT` and `FAIL` are terminal. No later event for that run should be emitted.
- `OTHER` may be sent any time before a terminal event, even before `START`.
- Events for a run are accumulative. Inputs and outputs may appear on `START`, on the terminal event, or both. A consumer must therefore merge events per `runId`.
- Batch jobs: `START`, optional `RUNNING`, one terminal event. Streaming and service jobs may restart, so do not rely on it.

### Failure-relevant facets
Field lists are from the spec's JSON Schemas under https://raw.githubusercontent.com/OpenLineage/OpenLineage/main/spec/facets/ unless noted.

| Facet | Where | Fields | Required |
|---|---|---|---|
| `errorMessage` (v1-0-1) | run | `message`, `programmingLanguage`, `stackTrace` (strings) | `message`, `programmingLanguage` |
| `parent` (v1-2-0) | run | `run.runId`, `job.{namespace,name}`, optional `root.{run,job}` | `run`, `job` |
| `schema` (v1-2-0) | dataset | `fields[]` with `name`, `type`, `description`, `ordinal_position`, nested `fields` | `name` per field |
| `outputStatistics` (v1-0-2) | output dataset | `rowCount`, `size`, `fileCount` (integers) | none |
| `inputStatistics` (v1-0-0) | input dataset | same three integers | none |
| `dataQualityMetrics` (v1-0-3) | input dataset | `rowCount`, `bytes`, `fileCount`, `lastUpdated`, `columnMetrics` (object per column) | `columnMetrics` |
| `dataQualityAssertions` (v1-2-0) | input dataset | `assertions[]` of `{assertion, success, column?}` | `assertions`; per item `assertion`, `success` |

Notes:
- The docs page for `dataQualityAssertions` shows `_schemaURL` 1-0-3 in its example and links 1-1-0 elsewhere, while the schema file is 1-2-0 (https://openlineage.io/docs/spec/facets/dataset-facets/data_quality_assertions). Docs lag the schema; treat the schema as authoritative.
- The object-model page places `dataQualityMetrics` and `dataQualityAssertions` on input datasets and `outputStatistics` on output datasets. Other run facets listed: `nominalTime`, `sql`. Dataset facets: `dataSource`, `lifecycleStateChange`, `version`. Job facets: `sourceCodeLocation`, `sourceCode`. Source: https://openlineage.io/docs/spec/object-model
- Every facet requires `_producer` and `_schemaURL` (BaseFacet). Custom facets are allowed, so a producer may add its own.
- What a failure investigator can read: the error text and stack (`errorMessage`), the failing run's place in a hierarchy (`parent`), the dataset shape at the time (`schema`, for drift), volume (`rowCount`, for drops and empties), and test outcomes (`dataQualityAssertions`). Staleness is only `lastUpdated` inside `dataQualityMetrics`. All are optional, so evidence is only as good as the producer.
- Lineage edges are not a separate object. They are implied by the `inputs` and `outputs` of each run. Column lineage is a separate facet (not examined here).

## 2. `openlineage-python` client

Source: https://pypi.org/pypi/openlineage-python/json (queried 2026-12-02).

- Version 1.55.0, uploaded 2026-10-29, single pure-Python wheel (130,784 bytes).
- Licence: Apache-2.0 (`license_expression`).
- `requires_python >=3.10`. Classifiers list 3.10 to 3.14 and `Operating System :: OS Independent`. Windows is not named explicitly; the wheel is pure Python.
- Core dependencies: `attrs>=20.0`, `python-dateutil>=2.8.2`, `pyyaml>=5.4`, `requests>=2.32.4`, `httpx2>=2.12.0`, `packaging>=21.0`. Extras (not installed by default): `kafka`, `fsspec`, `gcplineage`, `datazone`, `msk-iam`.
- Measured footprint on Windows, Python 3.13: resolves 17 packages (13 downloads), all pure Python or with Windows wheels. It pulls `httpx2`, `httpcore2`, `anyio`, `h11` as a transitive HTTP stack.
- It emits. Its transports are HTTP, async HTTP, console, file, Kafka, Datadog, GCP, DataZone, composite, transform and custom. File transport "designed mainly for integration testing": one file with newline-separated events (`append: true`) or one file per event. Console transport logs JSON. Source: https://openlineage.io/docs/client/python/configuration
- Offline reading and validation: the configuration page says nothing about reading events back or validating them against the spec, and I found no reader in the package description. Inferred consequence: ingest means parsing JSON ourselves. Typed attrs classes exist in the client (generated from the spec; `datamodel-code-generator` is in the `generator` extra), but I did not verify a parse-from-JSON API. The JSON Schemas are published (`https://openlineage.io/spec/2-0-2/OpenLineage.json` and per-facet URLs), so validation with the `jsonschema` package, or with Pydantic models of our own, is feasible without Marquez and without the client at all.
- A related package, `openlineage-integration-common` 1.55.0 (https://pypi.org/pypi/openlineage-integration-common/json), adds `openlineage-sql` (a compiled SQL parser) and `jinja2`. Not needed for reading events.
- Cost to adopt: adding the client makes sense only if we produce events (for example, a demo pipeline emitting to a file). For read-only ingest of event files, the client adds nothing that Pydantic and the published schemas do not. This matches the earlier decision to pin it behind an adapter (ticket 002).

## 3. Marquez

- Marquez receives OpenLineage events at an HTTP `/lineage` endpoint, versions jobs and datasets, and offers a web UI (port 3000) with a lineage graph and run history. Source: https://marquezproject.ai/docs/quickstart
- Licence: Apache-2.0. Source: https://raw.githubusercontent.com/MarquezProject/marquez/main/LICENSE
- Local cost: its compose file has two services, `marquez-api` and `marquez-db` (`postgres:14`), ports from env vars (API, admin, Postgres). No OpenSearch service is defined. Source: https://raw.githubusercontent.com/MarquezProject/marquez/main/docker-compose.yml
- Quickstart: clone the repo, run `./docker/up.sh --seed`. On Windows the docs ask for Git Bash, a local PostgreSQL 14, Docker and Docker Compose, and `core.autocrlf false` before cloning. Memory and CPU use are not documented. Source: https://marquezproject.ai/docs/quickstart
- Fit: it adds a store and UI, which Pipeline Autopsy would duplicate (it persists its own run and evidence in PostgreSQL). It is not required to read or validate events. On this Windows project Docker already runs inside WSL2 (CLAUDE.md), so it is feasible but adds a second Postgres and a clone of the Marquez repo for no ingest benefit. Inferred: skip for the MVP.

## 4. Dagster

### Event log
Dagster's event log is its own format, not OpenLineage. `DagsterEventType` members (source: https://raw.githubusercontent.com/dagster-io/dagster/master/python_modules/dagster/dagster/_core/events/__init__.py):
- Run: `PIPELINE_ENQUEUED`, `PIPELINE_DEQUEUED`, `PIPELINE_STARTING`, `PIPELINE_START`, `PIPELINE_SUCCESS`, `PIPELINE_FAILURE`, `PIPELINE_CANCELING`, `PIPELINE_CANCELED`, `RUN_SUSPENDED`, `RUN_RESUMED` (Python names `RUN_*`, stored values `PIPELINE_*`).
- Step: `STEP_START`, `STEP_SUCCESS`, `STEP_FAILURE`, `STEP_SKIPPED`, `STEP_UP_FOR_RETRY`, `STEP_RESTARTED`, `STEP_OUTPUT`, `STEP_INPUT`, `STEP_EXPECTATION_RESULT`, `STEP_WORKER_STARTING`, `STEP_WORKER_STARTED`.
- Asset: `ASSET_MATERIALIZATION_PLANNED`, `ASSET_MATERIALIZATION`, `ASSET_FAILED_TO_MATERIALIZE`, `ASSET_OBSERVATION`, `ASSET_HEALTH_CHANGED`, `ASSET_WIPED`.
- Asset checks: `ASSET_CHECK_EVALUATION_PLANNED`, `ASSET_CHECK_EVALUATION`.
- Other: `RESOURCE_INIT_*`, `HANDLED_OUTPUT`, `LOADED_INPUT`, `ENGINE_EVENT`, `HOOK_*`, `ALERT_*`, `FRESHNESS_STATE_*`, `LOGS_CAPTURED`, `CODE_LOCATION_UPDATED`.
- `DagsterEvent` is a ten-field named tuple (event type, job name, step handle, node handle, step kind, logging tags, event-specific data, message, pid, step key).
- `STEP_FAILURE` carries `StepFailureData`: `error` (a `SerializableErrorInfo`, truncated), `user_failure_data` (label, description, metadata) and `error_source` (`FRAMEWORK_ERROR`, `USER_CODE_ERROR`, `UNEXPECTED_ERROR`, `INTERRUPT`). Source: https://raw.githubusercontent.com/dagster-io/dagster/master/python_modules/dagster/dagster/_core/execution/plan/objects.py
- Asset checks: `AssetCheckResult` has a boolean `passed`; docs mention severity and metadata but do not document them. A failed check does not stop downstream assets unless `blocking=True`. Source: https://dagster.io/docs/guides/test/asset-checks
- Not verified: the exact fields of `AssetMaterialization` metadata (row counts and similar). Dagster has a metadata convention, but I did not read its page.

### OpenLineage from Dagster
- Dagster has no native OpenLineage emission that I could find. The route is the `dagster-openlineage` package, which the Dagster docs label community-maintained (via a web search summary of https://docs.dagster.io/integrations/libraries/openlineage; I did not fetch that page directly). PyPI lists its maintainer as the account `elementl` (Dagster Labs' former name; inferred, not stated) and no repository link.
- `dagster-openlineage` 0.2.1, released 2026-05-22. Requires Python >=3.10, `dagster>=1.11.6`, `openlineage-python>=1.7.0`, `cattrs`, `pyyaml`. No licence metadata on PyPI. Source: https://pypi.org/project/dagster-openlineage/
- It emits asset materialisations, observations, check evaluations and synthesised failures, plus schema, column-lineage and data-quality-assertion facets (assertions on input datasets), a nominal time from partition keys, and a custom `dagster_asset_check` run facet. Pipeline and step events carry over from v0.1. Failure reporting needs the polled sensor to survive process crashes. Emission is synchronous (2 s timeout, no retries, failures swallowed). The package page does not mention an `errorMessage` facet, row counts or the file transport, so those are unconfirmed. Known gaps include no SQL parsing and no IO-manager enrichment. The default namespace changed in v0.2, so it is moving. Source: https://pypi.org/project/dagster-openlineage/
- An older package, `openlineage-dagster`, exists and is described as needing maintainers (search result summary only).

### Install footprint
- `dagster` 1.13.31 (2026-11-19): Apache-2.0, `requires_python <3.15,>=3.11`, wheel 2.0 MB. About 31 direct dependencies including `grpcio>=1.66.2` on Python 3.13, `protobuf`, `sqlalchemy<3`, `alembic`, `rich`, `structlog`, and on Windows `pywin32` and `psutil`. Source: https://pypi.org/pypi/dagster/json
- Measured: `dagster` alone resolves about 53 packages on Windows with Python 3.13; `dagster` plus `dagster-openlineage` resolves 62 packages (grpcio 1.86.0, pywin32 312 and openlineage-python 1.55.0 included). For comparison, `openlineage-python` alone is 17.
- Dagster brings its own `sqlalchemy` and `alembic` requirements; both are already in this workspace, so a version conflict is possible but I did not test it against `uv.lock`.
- Running a Dagster pipeline to generate failures also needs `dagster-webserver` or `dagster dev` for the UI, which I did not measure. Executing assets in-process (`materialize`) and reading `DagsterInstance` event records needs only `dagster`; I did not run it.

## Implications for a 50-70 hour MVP

1. OpenLineage `RunEvent` JSON is a good canonical input: it has run state, job, datasets and failure facets, and its spec is public and versioned.
2. Do not depend on facets being present. Real producers may send `FAIL` with no `errorMessage`; Evidence from facets is opportunistic.
3. Reading events needs our own parser. The client is an emitter and gives no validation; use the published JSON Schemas or Pydantic models.
4. Merge events per `runId`: inputs, outputs and facets arrive across `START`, `RUNNING` and the terminal event.
5. `openlineage-python` is worth adding only to produce demo events. It costs 17 packages and no compiled code on Windows.
6. Skip Marquez. It adds a second Postgres and a repo clone and is not needed to read events.
7. Dagster costs about 53 packages (62 with the OpenLineage integration), with grpcio and pywin32 on Windows. Use it only if a Dagster-native fixture source is worth that.
8. Dagster's native log has the richest failure data (`STEP_FAILURE` with `error_source`, asset check results, `ASSET_FAILED_TO_MATERIALIZE`) but is a second format to model. The OpenLineage export from it is community code at version 0.2.1 and unproven for failures.
9. A cheaper route to realistic data: hand-written or generated OpenLineage JSON fixtures (the file transport's newline-delimited output is a natural fixture format), optionally with a small script using the client to emit them.
10. Open questions for later tickets: whether a verified parse-from-JSON API exists in the client; how Dagster materialisation metadata maps to row counts; whether `dagster-openlineage` can use the file transport; compatibility of Dagster's `sqlalchemy` and `alembic` pins with `uv.lock`.
