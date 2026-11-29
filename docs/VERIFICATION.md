# Verification

`scripts/verify.py` checks that a build works the way a user would use it. It runs the definition-of-done checks, then drives the real `datafoundry` CLI. Every check prints PASS, FAIL or SKIP. The results are also written to `verification-results/<UTC time>.md`, which git ignores, so you can compare runs.

## Running it

PostgreSQL must be running (see the README quick start). Point the script at the server's maintenance database, the same URL the PostgreSQL tests use:

```sh
export DATAFOUNDRY_TEST_DATABASE_URL=postgresql+psycopg://datafoundry:<password>@127.0.0.1:5432/postgres
uv run python scripts/verify.py                               # every stage
uv run python scripts/verify.py --stage eval --stage e2e      # chosen stages
```

In PowerShell, set the variable with `$env:DATAFOUNDRY_TEST_DATABASE_URL = "..."`. Without a URL, the PostgreSQL parts are reported as SKIP, not as failures. The script exits 1 if any check fails.

## What touches what

- **Your app database:** never touched. `DATAFOUNDRY_DATABASE_URL` from your shell is ignored.
- **The scratch database:** the `e2e` stage creates `datafoundry_verify_<random>`, migrates it, uses it, and drops it, even when a step fails.
- **Logs and reports:** written to a temporary directory and deleted afterwards. `~/.datafoundry/logs` and `~/.datafoundry/reports` are not touched.
- **Benchmark cache:** shared with normal use (`~/.datafoundry/benchmarks`), so a warm cache means no downloads. A cold cache downloads Chinook (1 MB, pinned by sha256).

## Stages

| Stage | Checks | Takes |
|---|---|---|
| `static` | `ruff check`, `ruff format --check`, `lint-imports`, `mypy` strict | ~20 s |
| `tests` | `pytest`; with a URL, also that no PostgreSQL test was skipped | ~30 s |
| `benchmark` | `pytest -m benchmark`: Chinook's download matches its ground truth, and LODO runs end to end | ~10 s |
| `eval` | `datafoundry eval` on Chinook and TPC-H (details below) | ~10 s |
| `e2e` | the full CLI on stripped TPC-H against a scratch database (details below) | ~30 s |

### `eval`

- One fold per database, and no fold model is trained on the database it scores.
- A fold model file is written per database.
- Pooled Relationship precision, pooled Key recall and ECE are within `EXPECTED`.
- The pass bar has all 7 checks, and `passed` agrees with them. Its misses are printed, not failed: today's two-database bar is expected to miss.
- The log has `eval.fold.completed` and `eval.completed`, all under the report's `trace_id`.
- Writing to an existing directory is refused.

### `e2e`

- `alembic upgrade head` on the scratch database.
- `source add`, then a duplicate name is refused.
- `snapshot take` twice: the second reuses the same snapshot as `unchanged`.
- `snapshot diff` of a snapshot with itself prints `No changes.`
- `analyze`: the run completes with the expected Key, Relationship and Finding counts, and records the shipped model's kind.
- `report`: writes `run.json`, and every claim has Evidence.
- Logs:
  - Every line has a 32-character `trace_id`.
  - The `run.completed` line has the run ID.
  - No line contains the database password or a `postgresql` URL.

## Adjusting it

The numbers a correct build should produce are in `EXPECTED` at the top of `scripts/verify.py`. Each is commented with where it comes from.

When a change moves a number on purpose, update `EXPECTED` in the same pull request and say why in the description. A better model will change the e2e counts, for example. A FAIL you did not expect is a regression: fix the code, not the expectation.

To add a check, call `v.record(stage, name, condition, detail)` inside a stage function. `v.command(...)` runs `uv run <args>` and records whether it exits as expected.

## What it does not cover

- PostgreSQL as a *source*. The e2e stage analyzes a SQLite source, while the PostgreSQL source path is covered by the `postgres` tests.
- The HTML report and Verdicts, which are not built yet.
- Mutation testing (`mutmut`). It needs WSL2 or Linux, so run it separately: `uv run --group mutation mutmut run`.
