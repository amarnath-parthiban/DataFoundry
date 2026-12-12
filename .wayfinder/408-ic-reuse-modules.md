---
id: "408"
title: Reuse of the earlier modules
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "400"
blocked_by: ["403"]
---

## Question

What does Intent Compiler take from Schema Archaeologist, Data Mirage, Pipeline Autopsy and ContractBreaker, through their `api` only? Decide:

- Schema Archaeologist: snapshots for column types, accepted Keys and Relationships to type joins and catch row-multiplying ones, table Roles, Findings as warnings in a plan. Whether only accepted claims count, or any selected claim.
- Data Mirage: a synthetic copy as the default place to try a workflow before it touches a real source.
- Pipeline Autopsy: whether a workflow run's events are ingested as a WorkflowRun it can investigate.
- ContractBreaker: anything at all, or nothing in the MVP.
- What moves into `packages/` because two modules need it, and what stays a dependency on another module's `api`.

## Resolution (2026-12-11)

Decided on 2026-12-11 from [403](403-ic-mvp-scope.md), [404](404-ic-ir-operations.md), [406](406-ic-validation-permissions.md) and [407](407-ic-execution-safety.md). It needed no further choice by the maintainer.

- **Schema Archaeologist, through `schema_archaeologist.api` only:**
  - **DataSources:** `get_source` and `list_sources`. The registry is the permission list (406). Passwords stay in their environment variables, as now.
  - **Types:** the latest snapshot's `SnapshotStructure` (`list_snapshots`, `get_snapshot`) gives each table's columns, `data_type` and nullability, and `type_family` maps each type to a family (404). Declared Keys and Relationships come from the same structure.
  - **Keys for the join warning:** declared Keys, and inferred Keys a person accepted with a Verdict (`get_claims` with their Verdicts). Claims that were only selected are guesses, so they do not count. A join on anything else gets 406's "may multiply rows" warning, worded "not a declared or accepted Key".
  - **Findings:** those of the source's latest AnalysisRun on a table the Intent reads are listed as warnings in the Plan, if there is a run. Roles are not used in the MVP.
  - **Source changed (407):** the runner reads the current structure of the tables a Plan reads through the same `api`'s schema reader. It stores no new snapshot.
  - **Benchmarks:** the demo and the evaluation use Northwind through `prepare_postgres`, pinned and checked like Schema Archaeologist's own evaluation (ticket 409). Chinook comes through `prepare_benchmark`, natively on SQLite, for integration tests that need no server. If tests need Northwind without a server, `prepare_sqlite_copy` is added to the `api`'s exports: an addition to the `api`, not a change to inference.
- **Data Mirage: nothing special.** A SyntheticDataset written as SQLite or Parquet can be registered as a DataSource and read like any other (403). Intent Compiler does not import `data_mirage`, and it does not try a Plan on a synthetic copy first.
- **Pipeline Autopsy: nothing in the MVP.** Writing a PlanRun's OpenLineage events for `autopsy ingest` is a later issue (407).
- **ContractBreaker: nothing.**
- **Shared packages:**
  - `source_access` for the read-only attach (407);
  - `ai` for the Ollama adapter and the shared answer checks (405);
  - `report_kit` for the Plan page and the result report (410).

  Nothing new moves into `packages/`. Type families stay in Schema Archaeologist. Data Mirage already imports them through that module's `api`, and a dependency on another module's `api` is the documented way to use them ([012](012-module-boundaries.md)).
- **Boundaries, enforced by import-linter when the module is created:**
  - `intent_compiler` imports `schema_archaeologist.api` only, and never `data_mirage`, `pipeline_autopsy` or `contract_breaker`.
  - `parser`, `ir` and `validation` import none of `duckdb`, `sqlalchemy`, `typer`, `fastapi` or `schema_archaeologist` (rule 3). Validation gets a source's tables, types, Keys and Findings as plain values through a port, a Catalog, filled by an adapter that calls Schema Archaeologist's `api`.
  - `compiler` may import `sqlglot`. Only `runtime` imports `duckdb` and `source_access`.
  - Other modules never import `intent_compiler`.

## OpenLineage events, issue #187 (2026-12-11)

- `intent report` also writes the PlanRun's OpenLineage RunEvents, `openlineage.jsonl`, which `autopsy ingest` reads. They are built from the stored PlanRun, its Plan and its events, so a PlanRun reported again gives the same file. Intent Compiler does not import `pipeline_autopsy`; the contract between them is the OpenLineage file.
- The PlanRun is the WorkflowRun (Job `plan_run`), and each Step that ran is a Job run with it as parent. The Workflow is the Intent (`datafoundry.intent.<first 16 of its hash>`), so Pipeline Autopsy compares a failed run with the earlier healthy runs of the same Intent.
- Datasets: a `read` Step reads its source table (`<kind>://<source>`), other Steps read the tables of the Steps they read (`duckdb://plan_run`), an `export` writes its folder name under `file://exports` (never a local path), and each Step that returns a table writes one, with its columns' names and families and its row count.
- Only durations are stored per Step, so a Step starts when the Step before it ended, counted from the PlanRun's start; Steps follow the order they ran in, exports and reports last. The failed Step ends when the PlanRun did, and the Steps after it have no events.
- The `errorMessage` facet holds the failure class, with a check's rule and count: never DuckDB's message, which can quote a value. A CLI test runs a Plan five times healthy and once with a failing check, ingests each file and finds the check's Step as the top Suspect.
