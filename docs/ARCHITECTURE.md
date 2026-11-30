# Architecture

DataFoundry is one modular monolith. Phase 1 has one module, Schema Archaeologist, and one app, the `datafoundry` CLI. This page says how the code is laid out, how a run flows through it, and where state lives. The decisions behind it are in [`.wayfinder/`](../.wayfinder/000-map.md) and [`docs/adr/`](adr/).

## Layout

```
apps/cli/                          datafoundry_cli: the composition root (Typer)
modules/schema_archaeologist/
  src/schema_archaeologist/
    api.py                         the only import the CLI may use
    domain/                        pure logic: candidates, features, scoring, selection, Findings, diff
    application/                   use cases (analysis, catalog, report, verdicts), ports, events
    infrastructure/                SQLAlchemy reflection, DuckDB probe, repositories, report pages
    evaluation/                    benchmarks, PostgreSQL loading, dirty variants, training, harness
    scoring_models/                the shipped model, the fold models and the hand-set prior
migrations/                        Alembic revisions for the app database (0001, 0002)
scripts/verify.py                  end-to-end verification (docs/VERIFICATION.md)
```

`packages/` does not exist yet: code moves there only when a second module needs it.

## Layers

`pyproject.toml` holds three import-linter contracts, and CI fails when one breaks:

1. **Layers, top to bottom:** `evaluation`, `infrastructure`, `application`, `domain`. A layer imports only layers below it.
2. **Framework-free core:** `domain` and `application` import none of SQLAlchemy, DuckDB, Typer, FastAPI, scikit-learn or Jinja2.
3. **The app uses the API:** `datafoundry_cli` imports only `schema_archaeologist.api`.

The application layer talks to the outside through ports (`application/ports.py`): `SchemaReader`, `DataProbe` and `ProbeSession`, plus the repositories. Infrastructure implements them. `api.connect()` wires the PostgreSQL adapters, and `api.in_memory()` wires in-memory ones for evaluation and tests. Both load the shipped scoring model.

## A run, end to end

```
source add ──> snapshot take ──> analyze ──────────────────────────────> report ──> verdict
  DataSource     SchemaSnapshot    AnalysisRun                              run.json   Verdict
  (no password)  (reflection,      profile -> candidates -> prune ->        run.html   (append-only)
                  content hash)    probe containment -> score -> select ->
                                   reconcile -> derive Findings -> persist
```

- **Reflection** (`SqlAlchemySchemaReader`) reads the structure on a read-only connection. PostgreSQL partitions and never-populated materialized views are not data assets.
- **Inference** runs blind to declarations. DuckDB profiles each column, attaching the source read-only. Key candidates come from uniqueness, and from a table's leading columns when those hold a Key (ADR 0005). Relationship candidates come from Keys. Candidates are pruned from the profiles, and containment is probed in DuckDB.
- **Scoring:** a scoring model (logistic regression coefficients in a JSON file) turns each candidate's features into a confidence. Every score keeps its per-feature contributions as Evidence.
- **Selection:** joint selection keeps the best-supported Keys and Relationships above the thresholds in `RunConfig`, and records each one's rivals and why they lost.
- **Reconciliation:** declared Keys and Relationships are checked against the data, and claims are marked as matching a declaration or not.
- **Findings:** orphaned values, violated declarations and tables with no Key.
- **Persist:** the run and everything it found are inserted in one transaction at the end. A failed run is recorded with its error and no results.

## State

- **App database:** PostgreSQL, from `DATAFOUNDRY_DATABASE_URL`, migrated by Alembic. It has seven tables: `workspace`, `data_source`, `schema_snapshot`, `analysis_run`, `column_profile`, `claim` and `verdict`. Nested documents are JSONB, validated by Pydantic and carrying a `schema_version` ([ADR 0003](adr/0003-hybrid-app-state-with-trigger-immutability.md)).
- **Immutability (rule 10):** triggers raise on UPDATE, DELETE and TRUNCATE of snapshots, runs, profiles, claims and Verdicts. Repositories offer no update or delete.
- **Files under `~/.datafoundry/`:** JSONL logs, one per invocation; reports; evaluations; and the benchmark cache.
- **Sources** are only ever read: read-only transactions on PostgreSQL, and `mode=ro` on SQLite.

## Events and IDs

Every invocation gets a `trace_id`, stamped on every log line by a filter that `apps/cli` installs. Events are stdlib `logging` records with an `event` field, written as flat JSON lines ([ticket 013](../.wayfinder/013-events-and-execution-ids.md)). Run and phase lines also carry the run ID. The domain layer logs nothing.

## Evaluation

`datafoundry eval` uses in-memory repositories and never touches the app database. It works as follows ([EVALUATION_STRATEGY.md](EVALUATION_STRATEGY.md)):

1. It prepares each benchmark once: a stripped SQLite file, or a stripped database on the server in `DATAFOUNDRY_BENCHMARK_DATABASE_URL`.
2. It runs inference once per benchmark.
3. It scores each one with a fold model trained on the others.
4. On PostgreSQL, it also scores each dirty variant.
5. It refits every fold once per left-out feature for the ablation.
6. It writes `evaluation.json`, `evaluation.html` and the models.

The shipped model in `scoring_models/` is copied from such a run, which is a deliberate commit.

## Pages

`run.html` and `evaluation.html` are rendered by Jinja2 in the infrastructure layer. Each inlines its script, its style and its data, and Cytoscape.js is vendored for `run.html`. A Content-Security-Policy forbids every fetch, and scripts run by nonce. Every name from a source is inserted with `textContent` ([THREAT_MODEL.md](THREAT_MODEL.md)).

## Not here yet

There is no FastAPI, no web app, no worker and no LLM call. The use-case functions are the seam a later API would wrap ([ticket 009](../.wayfinder/009-phase1-interface.md)). Rule 11 holds trivially: nothing in Phase 1 needs Ollama.
