---
id: "407"
title: Deterministic execution and its safety
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "400"
blocked_by: ["403"]
---

## Question

How does an approved plan run? Decide:

- The runtime: each operation compiled to SQL the compiler builds (with sqlglot or by hand) and run on DuckDB, or operations run one by one in Python; never SQL or code taken from a model.
- Determinism: the same workflow on the same snapshot gives the same result, and how that is checked (ordering, floating-point aggregates, time).
- Isolation: read-only connections to sources, results written only to a folder or database the user named, and limits on rows, memory and time.
- What happens when the source changed since the plan was validated: refuse, or validate again.
- Failure handling: a failed operation stops the run, nothing partial is published, and the run records which operation failed and why.
- Whether a workflow run emits OpenLineage events, so Pipeline Autopsy can investigate it (the blueprint's lifecycle).

## Resolution (2026-12-11)

Decided on 2026-12-11 from the research of [401](401-ic-tooling-state.md) and the decisions of [403](403-ic-mvp-scope.md), [404](404-ic-ir-operations.md) and [406](406-ic-validation-permissions.md). It needed no further choice by the maintainer.

- **The compiler** (`compiler/`) turns each Step of a checked Intent into one SQL statement, built as sqlglot expression objects from the IR, never from text. It renders them in DuckDB's dialect.
  - Table and column names reach SQL only as quoted identifiers, and literals only as typed literals.
  - Only ticket 404's expression nodes exist, so no file-reading or other function can appear.
  - No SQL or code from a model is run at any stage (the map's permanent boundary).
  - sqlglot moves from a dev dependency to the module's own dependencies, pinned to the locked major version. Golden tests fix the SQL each operation compiles to, so an upgrade that changes it fails a test.
- **The optimizer pass** runs after the type check and before compilation, on the IR. It applies three rules, and the Plan lists each Step it dropped with the rule's name:
  - two identical filters in a row become one;
  - a `select` followed by a `select` of a subset becomes the second alone;
  - a `sort` whose order the next Step discards (`aggregate`, `distinct`, `join` or another `sort`) is dropped, but never before a `limit`.

  Each rule has a test that the Plan gives the same result before and after, on Chinook and on the Northwind copy. Reordering is later (403); issue #186 added one move, below.
- **The runner** (`runtime/`) opens an in-memory DuckDB and attaches the source read-only with `source_access.attach_read_only`, the shared package Schema Archaeologist and Data Mirage use (ADR 0006).
  - It runs the Steps in order, each as a temporary table of the run.
  - A `check` runs a query counting the rows that break it. Any count above zero stops the run.
  - Sinks run last.
  - Auto-installing and auto-loading extensions are off: the extensions the source needs are loaded explicitly, cached as `docs/THREAT_MODEL.md` describes, so a run reaches no network beyond that first download.
- **Determinism:** the same Plan on the same source data gives byte-identical outputs.
  - Every output is in a total order: the last `sort`, with all columns as tie-breakers (ticket 404), or all columns ascending when the Intent has no `sort`.
  - Runs use `threads = 1`, so float sums and averages are added in one order.
  - No expression reads the clock or a random value.
  - A test runs a Plan twice and compares the SHA-256 of the result's canonical CSV. The evaluation repeats it on every case (ticket 409).
- **Isolation and limits:**
  - The source connection is read-only.
  - The run writes only to its own folder under `~/.datafoundry/intent-runs/<run-id>/` (the result as Parquet, and the report) and, for an `export`, to the new folder under `--out` (ticket 406).
  - Limits, each refused with its own class:
    - DuckDB's `memory_limit` defaults to 1 GB (`--memory-limit`);
    - a run is interrupted after 60 seconds (`--timeout`);
    - a result over 1,000,000 rows is refused (`--max-rows`).
  - The result is never put in the app database (ticket 410): it is a copy of source rows.
- **Source changed since the Plan:** a Plan records the snapshot it was checked against and a hash of the structure of each table it reads (columns, types, nullability). At run time the runner reads the current structure of those tables through Schema Archaeologist's `api` and compares the hashes.
  - If any table changed, the run is refused with `source_changed`. The person compiles again, which makes a new Plan with a new hash and, where needed, a new Approval (406). It is never checked again silently.
  - Changes to the data alone are not detected: a run reads the rows as they are when it runs, and records when that was.
- **Failure:**
  - The first failure stops the run: a broken check, an engine error, the timeout, a limit, or `source_changed`.
  - The temporary tables die with the in-memory database.
  - Exports and the report are written to a hidden `.<name>.partial` folder and renamed into place only after every Step has succeeded, so nothing partial is published. A failed run deletes its partial folder.
  - The PlanRun records the Step that failed and its failure class (`check_failed`, `engine_error`, `timeout`, `memory_limit`, `row_limit`, `source_changed`). For a check, it records the rule and the count of rows that broke it.
  - DuckDB's own message is printed for the person but not stored, because it can quote a value (as `docs/THREAT_MODEL.md` already does for profiling).
- **OpenLineage: not in the MVP.** A PlanRun emits DataFoundry's own structured events with its trace ID (rule 5; the event names are ticket 410's). Writing OpenLineage events that `autopsy ingest` could read is a later issue (ticket 408).

## Filter before join, issue #186 (2026-12-11)

- After the three drop rules, a fourth rule moves Steps: `filter_before_join`. A filter that is the only reader of a join, and reads columns of one side only, filters that side before the join instead. Before a left join only a filter on the left side moves, because one on the right side would keep, with nulls, the left rows it drops. A filter on a key both sides share is a left-side filter.
- The filter keeps its name, and the join's readers become the filter's, so every later Step reads the same rows. Each Step runs as a table of its own, so the join then holds only the rows the filter keeps.
- The Plan lists each Step moved (`moved`: the Step, the Step it now runs before, and the rule), and `plan.html` and `intent plan` show them. The Plan shown for approval is still the Plan that runs.
- `COMPILER_VERSION` is 2. A Plan that moved nothing leaves `moved` out of its hash, so the hash of a Plan stored before is unchanged.
- Tests: golden SQL, the cases that must not move, and a run on the Northwind copy for an inner join (right side) and a left join (left side) that gives the same rows and result hash as the Intent written with the filter first. No reference case in ticket 409's files has both a join and a filter, so the reference ceiling does not exercise the rule.
