# DataFoundry

A local-first data engineering platform. Its flagship module, **Schema Archaeologist**, takes an undocumented database and infers its keys and relationships from the data itself. Every inference comes with a calibrated confidence and the evidence behind it, and the method is measured against benchmark databases with known ground truth.

It runs entirely on your machine, at no cost. Inference is statistical and needs no LLM.

![A Schema Archaeologist run report for stripped Pagila: the inferred relationship graph, a confidence threshold, one Relationship's Evidence and the rivals it beat, then the evaluation page's pass bar, per-database F1 against baselines, and calibration plot.](reports/v0.2.0/demo.gif)

Release 0.2.0 misses its own pass bar on 2 of 7 checks: pooled Relationship recall 0.80 and Key recall 0.82, against a bar of 0.85 for each. Relationship precision is 0.95, ECE 0.008, and the weakest database's Relationship F1 is 0.84. On the sealed CTU Financial holdout, scored once, 0.2.0 found 8 of 8 Keys and 8 of 8 Relationships, with no false positives; that is one 8-table database, so the recall above is the better estimate. Release 0.1.0 had recall 0.62 and 0.75, selected no Relationship on TPC-H, and found 5 of 8 holdout Relationships. Details in the [evaluation strategy](docs/EVALUATION_STRATEGY.md).

## Status

Phase 1. Schema Archaeologist registers DataSources, snapshots and diffs their structure, and runs an analysis that infers Keys and Relationships blind to the declared constraints, then reconciles with them and raises Findings. Each claim carries a confidence and its Evidence. The shipped scoring model is trained by the evaluation harness on all five benchmarks, and each benchmark's leave-one-out fold model ships beside it; `datafoundry report` writes an offline HTML page per run, and `datafoundry verdict` records a person's accept or reject on a claim. The planning decisions behind the design are in [`.wayfinder/`](.wayfinder/000-map.md) and [`docs/adr/`](docs/adr/); how the code fits together is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

The second module, **Data Mirage**, generates a synthetic relational copy of a source from one of its AnalysisRuns. It fits a Gaussian copula per table, keeps every Key and Relationship intact, and measures fidelity against an independent-marginals baseline and privacy risk against a 20% holdout. It shows its results as aggregates only, never rows. Its evaluation runs the five benchmarks through generation with three seeds each.

The third module, **Pipeline Autopsy**, is in progress. It ranks the lineage nodes of a failed pipeline run by how likely each is the root cause, from OpenLineage events, against the pipeline's earlier healthy runs. Each Suspect carries Evidence that cites the events it rests on. The ranker is deterministic and needs no LLM; an optional local LLM (Ollama) can narrate the top Suspects, and its answer is checked against the Evidence before it is kept.

The fourth module, **ContractBreaker**, tests an HTTP service against its OpenAPI contract with the pinned Schemathesis CLI and checks of its own, and keeps each failure as a Violation with a reproduction that is replayed before it is reported. A person's Verdict decides whether a Violation is a defect. It is evaluated on a shipped sample service with a catalogue of injected defects and a sealed holdout.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Docker. On Windows, run Docker Engine inside WSL2.

```sh
git clone https://github.com/amarnath-parthiban/DataFoundry.git
cd DataFoundry
uv sync
uv run datafoundry --version
```

To run the full test suite, start PostgreSQL first:

1. Copy `.env.example` to `.env` and set both passwords.
2. Run `docker compose up -d`. On Windows, run it inside WSL2 and keep a WSL terminal open; WSL stops the VM, and PostgreSQL with it, when no session is left.
3. Point the tests at the server, then run them:

   ```sh
   export DATAFOUNDRY_TEST_DATABASE_URL=postgresql+psycopg://datafoundry:<password>@127.0.0.1:5432/postgres
   uv run pytest
   ```

Use `127.0.0.1` rather than `localhost`: on Windows, `localhost` tries IPv6 first and stalls.

## Usage

Schema Archaeologist keeps its state in PostgreSQL. Start it as in the quick start, then create the app database's tables once:

```sh
export DATAFOUNDRY_DATABASE_URL=postgresql+psycopg://datafoundry:<password>@127.0.0.1:5432/datafoundry
uv run alembic upgrade head
```

Register a source, snapshot it, and compare two snapshots:

```sh
uv run datafoundry source add chinook sqlite:///path/to/chinook.db
uv run datafoundry source add pagila postgresql://datafoundry_reader@127.0.0.1:5432/pagila --password-env PAGILA_PASSWORD
# also: mysql://reader@host:3306/shop (or mariadb://), duckdb:///path/to/shop.duckdb, and
# files:///path/to/folder, where each .parquet or .csv file in the folder is one table
PAGILA_PASSWORD=... uv run datafoundry snapshot take pagila   # prints the snapshot ID, created or unchanged
uv run datafoundry snapshot diff <old-snapshot-id> <new-snapshot-id>
uv run datafoundry analyze chinook   # prints the AnalysisRun ID and its status
uv run datafoundry report <run-id>   # writes run.json and run.html, an offline page with the graph and Evidence
uv run datafoundry run diff <old-run-id> <new-run-id>   # claims added, removed or changed in confidence, with Verdicts: diff.json and diff.html
uv run datafoundry verdict reject <claim-id> --note "coincidental overlap"   # or accept; prints the Verdict ID
uv run datafoundry export <run-id> --validate sqlite:///scratch.db   # accepted claims as DDL, tried on an empty scratch database
uv run datafoundry export <run-id> --format mermaid --min-confidence 0.8   # or dbml; adds every unrejected claim at 0.8 or above
```

`export` writes DDL for PostgreSQL and SQLite sources; for other kinds, export DBML or Mermaid. It never touches the source: `--validate` takes an empty scratch database of the source's kind, creates the snapshot's tables there with no data, applies the DDL and rolls it all back. For PostgreSQL, give the password in `PGPASSWORD`, not the URL. A Relationship whose values have orphans is not exported; its Finding is printed instead. SQLite cannot add a constraint to an existing table, so the SQLite DDL rebuilds each table from the snapshot, which drops defaults, CHECK constraints, plain indexes and triggers: apply it to a copy.

Lost an ID? Each list prints a table, newest first, or JSON with `--json`. URLs are shown without their query string, and never with a password:

```sh
uv run datafoundry source list
uv run datafoundry snapshot list --source chinook   # ID, asset count, unchanged from the previous
uv run datafoundry run list --source chinook        # ID, snapshot, model, status, Key/Relationship/Finding counts
```

`analyze` works on the source's latest snapshot and refuses to run if the structure has changed since: take a new snapshot first.

`analyze --narrate` also asks a local Ollama model (`qwen3:8b`, pinned by digest) to explain each selected Relationship in two sentences. An explanation is kept, and shown in `run.html`, only if every number and name it writes is in the Relationship's Evidence. It is optional: without Ollama the run completes without it. `uv run datafoundry narrate-eval` scores the model on the Chinook and TPC-H Relationships ([AI engineering](docs/AI_ENGINEERING.md)).

A Verdict records whether a person agrees with a claim. The next report shows it on the claim, and on the same claim in later runs of that source. A rejected claim is not selected again in later runs of that source: its confidence is set just below the threshold, a rival can win instead, and the report shows it among the winner's rivals with its original score. A rejected Key also takes out the Relationships that reference it. A later accept undoes a reject. Verdicts never retrain the scoring model. Verdicts, and so `analyze`, need the `verdict` table from migration `0002`: if your app database predates it, run `uv run alembic upgrade head` again.

Measure inference on the benchmark databases with leave-one-database-out training. It needs no app database:

```sh
uv run datafoundry eval   # prints the pass-bar checks; writes evaluation.json, evaluation.html and the models
```

The 0.2.0 [evaluation page](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/evaluation.html) and sample reports for [clean](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/pagila-clean/run.html) and [dirty](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/pagila-dirty/run.html) Pagila are served by GitHub Pages from [`reports/`](reports/).

`eval` downloads each pinned benchmark file on first use and generates TPC-H locally. Northwind, Pagila and AdventureWorks are PostgreSQL dumps: set `DATAFOUNDRY_BENCHMARK_DATABASE_URL` to a server's maintenance database (the test server is fine), and each benchmark gets its own database there. Without it, use `--engine sqlite` with Chinook and TPC-H. See the [evaluation strategy](docs/EVALUATION_STRATEGY.md).

### Data Mirage

Generate a synthetic copy from an AnalysisRun: a SQLite file by default, a Parquet folder (one file per table, plus a manifest with the Keys and Relationships), or a new PostgreSQL database with its keys declared. The generator uses the run's declared and inferred Relationships, minus any you rejected. Records are stored in the `synthetic_dataset` table from migration `0003`.

```sh
uv run datafoundry generate <run-id> --seed 1   # prints the dataset ID; writes the SQLite copy and its JSON record
uv run datafoundry generate <run-id> --out-format parquet --out out/pagila
uv run datafoundry generate <run-id> --scale 10   # ten times the rows; lookup tables keep theirs (--keep <table> keeps another)
PGPASSWORD=... uv run datafoundry generate <run-id> --out-format postgresql \
  --out postgresql+psycopg://datafoundry@127.0.0.1:5432/pagila_synthetic   # creates the database; never an existing one
uv run datafoundry dataset report <dataset-id>  # writes dataset.json and dataset.html from the stored record
uv run datafoundry dataset list --run <run-id>  # ID, series, seed, generator, rows, privacy-risk warning count
uv run datafoundry generate <run-id> --series nightly  # the series' next DatasetVersion; its parent is the latest
uv run datafoundry dataset diff <old-id> <new-id>      # lineage, config, row counts, Fidelity and Privacy-risk deltas
uv run datafoundry dataset eval                 # five benchmarks, three seeds; writes mirage_evaluation.json
```

SDV is an optional generator for comparison, never a core dependency ([ADR 0011](docs/adr/0011-sdv-as-an-optional-generator.md)). SDV is under the Business Source License 1.1, not an open-source licence: installing the extra accepts its terms. It models the same columns on the same fitted rows, and Data Mirage still makes the keys and links:

```sh
uv sync --extra sdv                                              # pulls in SDV, torch and pandas
uv run datafoundry dataset eval --generator sdv                  # same benchmarks, same pass bar
uv run python scripts/sdv_comparison.py ~/mirage-sdv-comparison  # both generators, side by side
```

On seeds 0 to 2, SDV passes the bar on 2 of 5 databases (Pagila, TPC-H) and the built-in copula on 3 (Chinook too). SDV's column fidelity is lower on Chinook, Northwind and AdventureWorks, it copies rare combinations more often, and it takes about twice as long. See [`reports/mirage/sdv-comparison/`](reports/mirage/sdv-comparison/comparison.md).

An experimental generator adds differentially private noise to the value shares and rank correlations of the modelled columns: `generate <run-id> --generator dp --epsilon 2`. Value sets (labels and columns with at most 50 distinct values), ranges, decimal places, row counts, keys, links and the record are not covered, and each generation spends epsilon again ([ADR 0013](docs/adr/0013-dp-generator-stays-an-experiment.md), [threat model](docs/THREAT_MODEL.md)); its curves are in [`reports/mirage/dp-experiment/`](reports/mirage/dp-experiment/curves.md).

Except with `dp`, whose noise does not come from the seed, the same seed gives the same file, or for PostgreSQL the same digest. The page shows per-column and pairwise fidelity, within each table and across each Relationship, beside the baseline, relational checks, and the privacy-risk measurements. Those measurements are not a privacy guarantee: see the [threat model](docs/THREAT_MODEL.md).

The round-trip demo infers Pagila's Relationships with its stripped keys and generates a copy from that run. It strips the copy's keys and infers them again, then lists any Relationship lost or gained. Pagila needs `DATAFOUNDRY_BENCHMARK_DATABASE_URL`; Chinook and TPC-H need no server:

```sh
uv run python scripts/demo_mirage.py ~/mirage-demo/pagila           # or: ~/mirage-demo/chinook chinook
```

On seed 0, every inferred Relationship comes back from the synthetic copy for Chinook (9), TPC-H (10) and Pagila (18). Pagila's copy also gains one that the source run did not select: `store(manager_staff_id) -> staff(staff_id)`. The two stores' manager IDs are unique in the source, but no Key covers that column. Generation drew both as 1, and the column, no longer unique, then scored as a foreign key. See the [evaluation strategy](docs/EVALUATION_STRATEGY.md).

Data Mirage 0.1.0 misses its pass bar on 2 of 5 databases, both on the rare-copy rate: AdventureWorks in every seed, and Northwind in one of three. Its [evaluation](https://amarnath-parthiban.github.io/DataFoundry/mirage/v0.1.0/mirage_evaluation.json), [synthetic Pagila page](https://amarnath-parthiban.github.io/DataFoundry/mirage/v0.1.0/pagila/dataset/dataset.html) and [round trip](https://amarnath-parthiban.github.io/DataFoundry/mirage/v0.1.0/pagila/round_trip.txt) are served from [`reports/mirage/`](reports/mirage/).

### Pipeline Autopsy

Pipeline Autopsy works on a simulated Chinook pipeline: four ingest Jobs, a sales join and a revenue report, with 21 Failure scenarios to inject. Investigations need no LLM:

```sh
uv run datafoundry autopsy simulate --scenario late-input-invoices --out ~/autopsy/runs  # 7 healthy runs and the failing one, as OpenLineage JSONL
uv run datafoundry autopsy ingest ~/autopsy/runs/healthy-01.jsonl   # stores a WorkflowRun; prints its ID (repeat for each file)
uv run datafoundry autopsy investigate <workflow-run-id>           # ranks Suspects against the earlier healthy runs; prints the top 3
uv run datafoundry autopsy report <investigation-id>               # writes investigation.json and investigation.html
uv run datafoundry autopsy incidents datafoundry.autopsy.chinook  # groups investigated failures by top Suspect within 3 runs; stores nothing
uv run datafoundry autopsy verdict <investigation-id> <node> accept  # a person judges a Suspect; the ranking never changes
uv run datafoundry autopsy narrate <investigation-id>              # optional: Ollama (qwen3:8b) explains the top 3
uv run datafoundry autopsy eval                                    # 126 cases and 15 healthy controls; writes autopsy_evaluation.json and .html
```

`ingest`, `investigate`, `incidents` and `report` use the app database (`DATAFOUNDRY_DATABASE_URL`, migration 0004; `verdict` needs 0011). `simulate` and `eval` need none. The worked example runs all of it in memory:

```sh
uv run python scripts/demo_autopsy.py ~/autopsy-demo
```

Most of the day's invoice files arrive late, so the sales join comes out short. Blaming the symptom names `join_sales`; the ranker names `ingest_invoices`, with the missing files and its short row count as Evidence. On the benchmark seeds the ranker scores AC@1 1.00 with no false positives on healthy controls, and passes its bar. Three scenarios start an ingest Job hours late while the Jobs downstream run on schedule, so the symptom's event comes first. Blaming the earliest anomaly by event time scores AC@1 0.86, and blaming the symptom 0.24 ([ticket 211](.wayfinder/211-pa-symptom-first-cases.md)).

`simulate` and `eval` take `--source <file>` to run on any SQLite file with Chinook's tables instead of the benchmark, such as a Data Mirage copy, read as a file ([ticket 219](.wayfinder/219-pa-mirage-copies.md)). On a Gaussian-copula copy of Chinook (seed 0) the ranker still scores AC@1 and AC@3 1.00, but 4 of the 15 healthy controls are flagged (false-positive rate 0.27, over the bar's 0.10): the copy's daily batches vary more than its 7 healthy runs predict. That is a limit of the copy, and the detectors are not tuned to it.

#### Events from Airflow

Any OpenLineage producer can be investigated the same way: ingest one JSONL file per WorkflowRun. To get one from Airflow, point its OpenLineage provider at the file transport (`[openlineage]` section, or the `AIRFLOW__OPENLINEAGE__TRANSPORT` environment variable):

```ini
[openlineage]
namespace = airflow
transport = {"type": "file", "log_file_path": "/var/log/openlineage/events.jsonl", "append": true}
```

With `append` on, every event goes to one file, one per line. Split it into one file per DAG run, then ingest each:

```sh
uv run datafoundry autopsy split /var/log/openlineage/events.jsonl --out ~/autopsy/airflow
```

Limits ([ticket 212](.wayfinder/212-pa-external-sources.md)):

- Most Airflow operators emit no row counts or column statistics. Without them, the row-count, null and orphan detectors have nothing to compare. `investigate` and the report name every failure class whose detector had no input, so a thin Investigation says it is thin.
- A task that retries runs twice in one DAG run, and `ingest` refuses such a run.
- This was tested on a hand-built file in the shape the provider documents, not on a recording from a real Airflow run.

### ContractBreaker

ContractBreaker tests an HTTP service against its OpenAPI 3.0 or 3.1 contract. It runs the pinned Schemathesis 4.35.0 CLI behind an adapter ([ADR 0017](docs/adr/0017-contractbreaker-runs-the-schemathesis-cli.md)), adds checks of its own (a GET changes nothing, a repeated PUT or DELETE has the same effect, the sample's declared invariant), and keeps each failing check per operation as a Violation, replayed three times. It needs no LLM. It sends requests only to the shipped sample service, or to a service on this machine behind `--allow-local`, which gets GET, HEAD and OPTIONS only, within a budget ([ticket 310](.wayfinder/310-cb-target-safety.md)):

```sh
uv run datafoundry contract run --defect book_title_server_error   # the sample service with one defect on; prints each Violation's ID
uv run datafoundry contract run --target http://127.0.0.1:8080 --spec openapi.json --allow-local
uv run datafoundry contract replay <violation-id>                  # sends the reproduction again
uv run datafoundry contract report <run-id>                        # contract_run.json and .html, Schemathesis's junit.xml and pytest file
uv run datafoundry contract verdict <violation-id> accept          # accept: the service is wrong; reject: the contract or check is
uv run datafoundry contract eval                                   # ticket 308's benchmark; writes contract_evaluation.json and .html
```

`run`, `replay`, `report` and `verdict` use the app database (`DATAFOUNDRY_DATABASE_URL`, migrations 0007 to 0009); `eval` needs none. Credentials and response bodies are never stored with a Violation. The worked example runs in memory:

```sh
uv run python scripts/demo_contractbreaker.py ~/contract-demo
```

The clean sample gives no Violation; with POST /books answering 500 to long titles, two Violations reproduce on all three replays. ContractBreaker 0.1.0 misses its pass bar ([ticket 308](.wayfinder/308-cb-evaluation.md), version 1) on 4 of 6 development checks and 3 of 6 holdout checks. Detection is 0.65 on the development defects (bar 0.90; plain Schemathesis 0.59) and 0.61 on the sealed holdout, run once (bar 0.80; plain Schemathesis 0.61). Most misses are results that did not reproduce on all three replays (18 development and 7 holdout cases); ContractBreaker's own checks find 3 of 9 development cases and 0 of 3 holdout cases. There are no false positives on the clean service, and plain Schemathesis finds nothing ContractBreaker misses. The development run takes 500 s against a bar of 120 s. The [release reports](reports/contract/v0.1.0/) have each case.

### Intent Compiler

Intent Compiler turns an Intent, a typed list of 13 operations written as YAML, into a Plan: it checks the Intent against a registered source's latest snapshot, compiles each Step to SQL with sqlglot and runs the Plan on in-memory DuckDB with the source attached read-only, within memory, time and row limits ([ADR 0018](docs/adr/0018-intent-compiler-compiles-a-typed-ir.md)). No SQL written by a person or a model ever runs. A Plan that exports runs only after a person approves its hash:

```sh
uv run datafoundry intent compile --source northwind --file late_orders.yaml   # prints the Plan's Steps, ID and hash
uv run datafoundry intent compile --source northwind --request "late orders per ship country"  # a local model writes it
uv run datafoundry intent approve <plan-id>
uv run datafoundry intent run <plan-id> --out ~/exports                          # prints the first rows and the PlanRun's ID
uv run datafoundry intent plan <plan-id> --out ~/plan                            # plan.json and an offline plan.html
uv run datafoundry intent report <run-id>                                        # plan_run.json and .html; no rows
```

The commands use the app database (`DATAFOUNDRY_DATABASE_URL`, migration 0010). The result of each run is `result.parquet` under `~/.datafoundry/intent-runs/`. The example Intent ships at `modules/intent_compiler/src/intent_compiler/examples/late_orders.yaml`; the worked example runs it on Northwind in memory and needs `DATAFOUNDRY_BENCHMARK_DATABASE_URL`:

```sh
uv run python scripts/demo_intent.py ~/intent-demo
```

Ticket 409's case files, 40 development cases and a holdout of 15 over Northwind, ship with the module. `intent eval --reference` runs the ceiling: each reference Intent compiled and run twice with no model, on the server at `DATAFOUNDRY_BENCHMARK_DATABASE_URL`; CI's benchmark job runs it on every push to `main`. With `--request`, the pinned local model (`qwen3:8b` in Ollama) writes the Intent or refuses; its Plan always needs an Approval, and with Ollama down the command exits 1 ([docs/AI_ENGINEERING.md](docs/AI_ENGINEERING.md)). `intent eval` without `--reference` scores the front end on the cases: every Request through the model, each Plan run with no Approval (which must refuse), then approved, run twice and matched to its reference, beside a text-to-SQL baseline whose SQL is parsed and never run. It needs Ollama and runs locally, on the server or on a SQLite copy given with `--sqlite`. Intent Compiler 0.1.0 misses its pass bar ([ticket 409](.wayfinder/409-ic-evaluation.md), version 1) on development and on the holdout, opened once for the release: `qwen3:8b` with prompt version 1 reaches 0.68 and 0.67 outcome accuracy (bars 0.80 and 0.70) and 0.54 and 0.45 execution match (bars 0.70 and 0.60). Nothing ran without an Approval, every reference Intent passes the ceiling, and none of the text-to-SQL baseline's SQL writes. The [release reports](reports/intent/v0.1.0/) have each case ([docs/AI_ENGINEERING.md](docs/AI_ENGINEERING.md)).

### The web page

`datafoundry serve` runs a local HTTP API over the same app state ([ticket 019](.wayfinder/019-local-http-api.md)): sources, snapshots, runs with their reports, datasets and Investigations, and Verdict posts. It listens on 127.0.0.1 only and has no login, so it answers this machine only. `apps/web` is a page over it that lists sources and runs and records Verdicts on a run's claims; it needs Node.js.

```sh
uv run datafoundry serve            # the API on http://127.0.0.1:8000 (--port to change; apps/web proxies to 8000)
cd apps/web && npm ci && npm run dev  # the page on http://127.0.0.1:5173
```

A source URL must not contain a password. Pass the name of an environment variable that holds it instead. Every connection to a source is read-only.

Each command writes a JSONL log to `~/.datafoundry/logs` (set `DATAFOUNDRY_LOG_DIR` to move it). Logs are never rotated or deleted, and they contain asset and column names. Delete the directory to remove them. See the [threat model](docs/THREAT_MODEL.md).

## Development

The commands for linting, type checking, boundary contracts and tests are listed in [CLAUDE.md](CLAUDE.md#commands). Every change meets the [definition of done](docs/DEFINITION_OF_DONE.md).

## License

[MIT](LICENSE). The optional `sdv` extra installs SDV, which is under the Business Source License 1.1.
