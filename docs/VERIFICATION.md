# Verification

`scripts/verify.py` checks that a build works the way a user would use it. It runs the definition-of-done checks, then drives the real `datafoundry` CLI. Every check prints PASS, FAIL or SKIP. The results are also written to `verification-results/`, which git ignores, in three forms named by the UTC start time: `.md` (a table of checks), `.json` (the same checks plus stage timings and the commit) and `.html` (a page you can open offline: what failed, time per stage, and checks across every run kept in the folder).

## Running it

PostgreSQL must be running (see the README's installation section). Point the script at the server's maintenance database, the same URL the PostgreSQL tests use:

```sh
export DATAFOUNDRY_TEST_DATABASE_URL=postgresql+psycopg://datafoundry:<password>@127.0.0.1:5432/postgres
uv run python scripts/verify.py                               # every stage
uv run python scripts/verify.py --stage eval --stage e2e      # chosen stages
```

In PowerShell, set the variable with `$env:DATAFOUNDRY_TEST_DATABASE_URL = "..."`. Without a URL, the PostgreSQL parts are reported as SKIP, not as failures. The script exits 1 if any check fails.

## What touches what

- **Your app database:** never touched. `DATAFOUNDRY_DATABASE_URL` from your shell is ignored.
- **Your local app state:** never touched. Every command gets a temporary `DATAFOUNDRY_STATE_DIR`, and the test suite sets its own.
- **The scratch databases:** the `e2e` and `verdict` stages each create `datafoundry_verify_<random>`, migrate it, use it, and drop it, even when a step fails.
- **The benchmark databases:** with a URL, `benchmark`, `eval`, `engine-parity` and `dirty` build one database per PostgreSQL benchmark, `datafoundry_bench_<name>_<hash>`, and its dirty variant, `datafoundry_bench_<name>_dirty_<hash>`, the first time, and reuse them afterwards. The `benchmark` stage also builds a declared copy, `datafoundry_bench_declared_<random>`, per PostgreSQL download and drops it. The same URL is passed as `DATAFOUNDRY_BENCHMARK_DATABASE_URL`.
- **Logs and reports:** written to a temporary directory and deleted afterwards. `~/.datafoundry/logs` and `~/.datafoundry/reports` are not touched.
- **Benchmark cache:** shared with normal use (`~/.datafoundry/benchmarks`), so a warm cache means no downloads. A cold cache downloads Chinook (1 MB) and, with a URL, Northwind, Pagila and AdventureWorks (about 15 MB in all) and employees (about 170 MB), each pinned by sha256.

## Stages

| Stage | Checks | Takes |
|---|---|---|
| `static` | `ruff check`, `ruff format --check`, `lint-imports`, `mypy` strict | ~20 s |
| `tests` | `pytest`; with a URL, also that no PostgreSQL test was skipped | ~30 s |
| `benchmark` | `pytest -m benchmark`: each download (Chinook; with a URL, also Northwind, Pagila, AdventureWorks and employees) matches its ground truth, which holds on the stripped data, and LODO runs end to end; with a URL, also that none was skipped | ~30 s warm, minutes cold |
| `eval` | `datafoundry eval`: every benchmark on PostgreSQL with a URL, else Chinook and TPC-H on SQLite (details below) | ~1 min |
| `e2e` | the full CLI on stripped TPC-H against a scratch database (details below) | ~30 s |
| `report-html` | `run.html` for stripped Chinook, written with in-memory app state (details below) | ~10 s |
| `verdict` | Verdicts through the CLI on stripped Chinook against a scratch database (details below) | ~30 s |
| `engine-parity` | Northwind analyzed on PostgreSQL and on its SQLite copy with the shipped model (details below) | ~10 s |
| `dirty` | `datafoundry eval` on Chinook and Northwind with their dirty variants (details below) | ~30 s |

### `eval`

- One fold per database, every database on the chosen engine, and no fold model is trained on the database it scores.
- A fold model file is written per database, and so is the model a release ships, trained on every database.
- `evaluation.html` passes the same offline checks as `run.html`: a CSP with `default-src 'none'`, nothing loaded from outside the file, and the embedded JSON equal to `evaluation.json`.
- Pooled Relationship precision, pooled Key recall and ECE are within `EXPECTED`.
- The pass bar has all 7 checks, and `passed` agrees with them. Its misses are printed, not failed: the pass bar is the evaluation's verdict on the model, not a regression guard.
- The ablation has one row per feature (16), and each row's deltas are against the full model.
- On PostgreSQL every database has a dirty variant; on SQLite none does.
- The log has `eval.fold.completed` and `eval.completed`, all under the report's `trace_id`.
- Writing to an existing directory is refused.

### `e2e`

- `alembic upgrade head` on the scratch database.
- `source add`, then a duplicate name is refused.
- `snapshot take` twice: the second reuses the same snapshot as `unchanged`.
- `snapshot diff` of a snapshot with itself prints `No changes.`
- `analyze`: the run completes with the expected Key, Relationship and Finding counts, and records the shipped model's kind (`trained`).
- `report`: writes `run.json` and `run.html` (checked as in `report-html`), and every claim has Evidence.
- `generate` (Data Mirage), twice with one seed: the two SQLite files have the same SHA-256, which the record states; every Key and Relationship check is zero; row counts match the source; SQLite's `foreign_key_check` is empty; a third `generate` onto the same file is refused; `dataset report` rebuilds from the stored record a `dataset.json` equal to the record beside the file, and a `dataset.html` that works offline and embeds the same record.
- Logs:
  - Every line has a 32-character `trace_id`.
  - The `run.completed` line has the run ID.
  - No line contains the database password or a `postgresql` URL, `generate`'s lines included.

### `report-html`

- `run.html` has a Content-Security-Policy with `default-src 'none'`, so a browser fetches nothing.
- No `src`, `href` or `action` points outside the file, and no CSS loads a URL.
- The JSON embedded in the page parses to exactly the document in `run.json`.
- Cytoscape.js and the page script are inlined.
- Every claim's ID is in the page, so each has its `verdict` command.

### `verdict`

- `analyze` stripped Chinook, then `verdict reject` a Relationship with a note and `verdict accept` a Key. Both print the Verdict's ID.
- A Verdict on an unknown claim ID exits 1.
- `analyze` again: the new run's report shows the accept on the matching Key, as made in the first run, with its confidence unchanged.
- A rejected claim is not selected again: the rejected Relationship is not in the new run, and the new run's config lists the reject's ID in `verdict_ids` (ticket 017).
- The first run's `run.html`, written again, shows the note, and passes the `report-html` checks.
- `UPDATE verdict` raises: the table is append-only.
- The log has one `verdict.recorded` event per Verdict, and the note appears in no log line.

### `engine-parity`

- Chinook, stripped on SQLite and copied from there into a DuckDB file and a folder of Parquet files, gives identical Keys and Relationships on all three. This part needs no PostgreSQL URL.
- Northwind, stripped on PostgreSQL and copied from there into SQLite, gives identical Keys and Relationships on both engines (ticket 008), schema names aside.
- Each selects at least one Key and one Relationship, so an empty match cannot pass.

### `dirty`

- One dirty variant per database.
- Each has a recorded orphaned subset and one violated declaration, every injection at a 1–5% rate and at most 5% of the column's non-null rows.
- The violated declaration is reported as a Finding.
- Every dirty-data miss is an injected Relationship, the orphaned-values Findings are scored against the orphaned set, and the dead-column Findings against the injected column.
- Relationship recall under dirt is reported beside clean recall. Its value is not checked: it is a measurement, not a guard.

## Adjusting it

The numbers a correct build should produce are in `EXPECTED` at the top of `scripts/verify.py`. Each is commented with where it comes from.

When a change moves a number on purpose, update `EXPECTED` in the same pull request and say why in the description. A better model will change the e2e counts, for example. A FAIL you did not expect is a regression: fix the code, not the expectation.

To add a check, call `v.record(stage, name, condition, detail)` inside a stage function. `v.command(...)` runs `uv run <args>` and records whether it exits as expected.

## What it does not cover

- PostgreSQL, MySQL and MariaDB as *sources*. The e2e stage analyzes a SQLite source, while the PostgreSQL source path is covered by the `postgres` tests and the MySQL path by the `mysql` test, which runs in CI against MariaDB.
- The web page. `pytest -m browser` checks it in Chromium: CI runs it on every pull request, and `CLAUDE.md` says what it needs.
- How `run.html` looks. The checks prove it is offline and carries the right data; open it in a browser to judge the page.
- Mutation testing (`mutmut`). See below.

## Mutation testing

mutmut needs WSL2 or Linux. `.github/workflows/mutation.yml` runs it weekly and on demand, one job per module, on the domain layer only (ticket 006). To run it yourself: `uv sync --group mutation`, then `uv run --no-sync mutmut run` from `modules/schema_archaeologist` or `modules/data_mirage`; `uv run --no-sync mutmut results` lists the survivors.

The score is killed / (killed + survived): mutants with no covering test, timeouts and suspicious ones are left out. Each job writes it to the job summary and the log. A module with a minimum (`matrix.minimum` in the workflow) fails its job when the score is under it, or when mutmut produces no stats or scores no mutant. That last case usually means a test fails in the copy mutmut runs from `modules/<module>/mutants/`: reach repository files through the `repo_root` fixture, never by counting parent folders.

| Module | Baseline | Minimum |
|---|---|---|
| Schema Archaeologist | 76.1%: 1086 killed, 342 survived of 1429 mutants | 73% |
| Data Mirage | 78.6%: 1760 killed, 480 survived of 2265 mutants | none yet |

Both baselines are from run 47108961934 (2026-12-03). The minimum sits three points under the baseline: Hypothesis draws new examples each run, so the score moves a little. Data Mirage gets its minimum the same way once a few weekly runs on `main` confirm its baseline.

When tests that kill more mutants land, raise the minimum in the same pull request. Do not lower it to make a run pass: fix the tests, or say in the pull request why the score dropped.
