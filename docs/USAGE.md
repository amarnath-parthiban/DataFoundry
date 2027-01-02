# Using DataFoundry

Every command by module, with what it writes and what it refuses. For a first run, start with the [quick start](../README.md#quick-start). The [website](https://amarnath-parthiban.github.io/DataFoundry/) explains each module with a worked example.

Schema Archaeologist's commands need no setup: they keep their state in a [local file](#the-local-app-state). The other modules' commands keep theirs in PostgreSQL, so set it up before you use them ([installation](../README.md#installation)). Each prints the ID that the next one takes, and `--help` lists its options.

- [Schema Archaeologist](#schema-archaeologist)
- [Data Mirage](#data-mirage)
- [Pipeline Autopsy](#pipeline-autopsy)
- [ContractBreaker](#contractbreaker)
- [Intent Compiler](#intent-compiler)
- [The web page and API](#the-web-page-and-api)
- [The local app state](#the-local-app-state)
- [Logs and data](#logs-and-data)

## Schema Archaeologist

Register a source, snapshot its structure, and analyze it. The analysis infers Keys and Relationships blind to the declared constraints, then reconciles with them and raises Findings where the data disagrees.

```sh
uv run datafoundry source add chinook sqlite:///path/to/chinook.db
uv run datafoundry source add pagila postgresql://datafoundry_reader@127.0.0.1:5432/pagila --password-env PAGILA_PASSWORD
# also mysql:// (or mariadb://), duckdb:///path/to/shop.duckdb, and files:///path/to/folder,
# where each .parquet or .csv file in the folder is one table; a MySQL or MariaDB server on another
# machine needs --allow-remote, since its certificate is not verified
uv run datafoundry source mark pagila --production       # no command reads it now; undo with --not-production
PAGILA_PASSWORD=... uv run datafoundry snapshot take pagila   # prints the snapshot ID, created or unchanged
uv run datafoundry snapshot diff <old-snapshot-id> <new-snapshot-id>
uv run datafoundry analyze chinook          # prints the AnalysisRun ID and its status
uv run datafoundry report <run-id>          # run.json and run.html: the graph, each claim's Evidence and rivals
uv run datafoundry document <run-id>        # document.html: the tables and joins in plain words, to send to a colleague
uv run datafoundry run diff <old-run-id> <new-run-id>   # claims added, removed or changed: diff.json and diff.html
uv run datafoundry verdict reject <claim-id> --note "coincidental overlap"   # or accept
uv run datafoundry export <run-id> --validate sqlite:///scratch.db   # accepted claims as DDL, tried on an empty scratch database
uv run datafoundry export <run-id> --format mermaid --min-confidence 0.8   # or dbml
```

Each list prints a table, newest first, or JSON with `--json`: `source list`, `snapshot list --source <name>`, `run list --source <name>`. URLs are shown without their query string and never with a password.

Register a reader role on a non-production copy. A live database you want listed but never read gets `--production` in `source add`, or `source mark <name> --production` later: `snapshot take`, `analyze`, `generate`, `intent compile` and `intent run` then refuse it before they connect, and `source list` and the page show the mark. Runs, reports and copies made before stay readable. The mark guards against a mistake, not against a person: anyone who can run the command can clear it.

- `analyze` works on the source's latest snapshot and refuses to run if the structure has changed since.
- A rejected claim is not selected again in later runs of that source: a rival can win instead, and the report shows the rejected one among its rivals. A rejected Key also takes out the Relationships that reference it. A later accept undoes a reject.
- `analyze` also keeps the Keys and Relationships it nearly selected, as undecided claims. `report` lists them with their Evidence and the reason, apart from the selected ones, and `verdict accept` or `verdict reject` works on them too. Until you accept one, no other module uses it, and `export` leaves it out in any case.
- `document` writes one offline page for somebody who has never seen DataFoundry. It opens on the most used tables, and has a sheet per table (likely purpose, Key, joins, open questions, columns), a search for a table or column, and one list of every open question. It holds names and counts, never a value or a score, but a name can be private too: read it before you send it. A claim you accepted is shown as confirmed by a person, and a rejected one is left out, so record your Verdicts first and write it again after new ones. It prints the sheet that is open. With script turned off it has no search and shows, and prints, every table in turn.
- `export` writes DDL for PostgreSQL and SQLite sources, and DBML or Mermaid for any. It never touches the source. `--validate` creates the snapshot's tables in an empty scratch database of the same kind, applies the DDL and rolls it all back. A Relationship whose values have orphans is not exported; its Finding is printed instead. SQLite cannot add a constraint to an existing table, so its DDL rebuilds each table: apply it to a copy.
- `analyze` reads a PostgreSQL, MySQL or MariaDB source at one moment: a row written while it copies the tables is in none of the copies. A SQLite, DuckDB or file source is read table by table, so a row written meanwhile can look like an orphan. Analyze a copy of a file that something else is writing to.
- A DuckDB file source can be written by DuckDB 1 or 2. A table in a nested schema, which only DuckDB 2 can make, is not supported: `analyze` stops with a catalog error.
- `analyze --no-values` stores no value read from the source. Without it, a run keeps each column's minimum and maximum, and a stored run cannot be changed. The claims are the same either way. See [the threat model](THREAT_MODEL.md#raw-values) for what is still stored.
- `analyze --narrate` asks a local Ollama model (`qwen3:8b`, pinned by digest) to explain each selected Relationship. An explanation is kept only if every number and name in it is in the Evidence; without Ollama the run completes without one.

**Evaluation.** `uv run datafoundry eval` trains and scores leave-one-database-out on Chinook, TPC-H, Northwind, Pagila, AdventureWorks and employees, with dirty variants and a feature ablation, and writes `evaluation.html`. It downloads each pinned benchmark on first use and generates TPC-H locally. The PostgreSQL dumps need `DATAFOUNDRY_BENCHMARK_DATABASE_URL` set to a server's maintenance database; without it, use `--engine sqlite` with Chinook and TPC-H.

Release 0.2.0 misses its pass bar on 2 of 7 checks: pooled Relationship recall 0.80 and Key recall 0.82, against 0.85 each. Relationship precision is 0.95, the expected calibration error 0.008, and the weakest database's Relationship F1 0.84. On the sealed CTU Financial holdout, scored once, it found 8 of 8 Keys and 8 of 8 Relationships with no false positives. That holdout is retired: 0.1.0 had been scored on it and its misses shaped this release, so the result is not independent evidence. A new one, MusicBrainz, stays sealed for the next release. See the [0.2.0 evaluation](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/evaluation.html) and sample reports for [clean](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/pagila-clean/run.html) and [dirty](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/pagila-dirty/run.html) Pagila.

## Data Mirage

Generate a synthetic copy from an AnalysisRun. Data Mirage fits a Gaussian copula per table on 80% of the rows, keeps every Key and Relationship intact, and measures fidelity against an independent-marginals baseline and privacy risk against the held-out 20%. Its pages show aggregates only, never rows.

```sh
uv run datafoundry generate <run-id> --seed 1                       # a SQLite copy and its JSON record; prints the dataset ID
uv run datafoundry generate <run-id> --out-format parquet --out out/pagila
uv run datafoundry generate <run-id> --scale 10                     # ten times the rows; lookup tables keep theirs
PGPASSWORD=... uv run datafoundry generate <run-id> --out-format postgresql \
  --out postgresql+psycopg://datafoundry@127.0.0.1:5432/pagila_synthetic   # creates a new database, never an existing one
uv run datafoundry generate <run-id> --no-baseline                  # the same copy, in about a third less time
uv run datafoundry generate <run-id> --series nightly                # the series' next DatasetVersion
uv run datafoundry dataset report <dataset-id>                       # dataset.json and dataset.html
uv run datafoundry dataset diff <old-id> <new-id>                    # lineage, config, row counts, fidelity and privacy deltas
uv run datafoundry dataset eval                                      # six benchmarks, three seeds each
```

- The same seed gives the same file. A Parquet file also names the DuckDB version that wrote it, so after a DuckDB upgrade its bytes differ and its rows do not. The privacy measurements are not a privacy guarantee: see the [threat model](THREAT_MODEL.md).
- SDV is an optional generator for comparison, never a core dependency ([ADR 0011](adr/0011-sdv-as-an-optional-generator.md)). It is under the Business Source License 1.1, not an open-source licence: `uv sync --extra sdv` accepts its terms. On seeds 0 to 2 it passes the bar on 2 of 5 databases to the copula's 3, copies rare combinations more often and takes about twice as long ([comparison](../reports/mirage/sdv-comparison/comparison.md)).
- An experimental generator adds differentially private noise to the modelled columns' value shares and rank correlations: `generate <run-id> --generator dp --epsilon 2`. What it does not cover is listed in [ADR 0013](adr/0013-dp-generator-stays-an-experiment.md); its curves are in [`reports/mirage/dp-experiment/`](../reports/mirage/dp-experiment/curves.md).

Data Mirage 0.1.0 misses its pass bar on 2 of 5 databases, both on the rare-copy rate: AdventureWorks in every seed and Northwind in one of three. On seed 0, every inferred Relationship of Chinook (9), TPC-H (10) and Pagila (18) comes back when Schema Archaeologist analyzes the copy. See the [synthetic Pagila page](https://amarnath-parthiban.github.io/DataFoundry/mirage/v0.1.0/pagila/dataset/dataset.html) and the [round trip](https://amarnath-parthiban.github.io/DataFoundry/mirage/v0.1.0/pagila/round_trip.txt).

## Pipeline Autopsy

Pipeline Autopsy reads a pipeline's OpenLineage events and ranks its lineage nodes as Suspects against the pipeline's earlier healthy runs. Each Suspect cites the events its Evidence rests on. A simulated Chinook pipeline, with 21 Failure scenarios to inject, is built in.

**What it cannot diagnose.** Wrong values whose counts and null shares look normal; a cause outside the lineage, such as expired credentials; a failure before there are five healthy runs to compare with; and, unless the producer sends statistics facets, fewer rows, more nulls or broken references. Most producers send none ([ticket 212](../.wayfinder/212-pa-external-sources.md)). A Suspect that ranks first is where to look first, not a proven cause.

**What it compares with.** The pipeline's last 30 runs that finished before the failed one, and at least five. A run can finish with bad data. To keep one out of later comparisons, investigate it and accept the Suspect that was at fault (`autopsy verdict`); rejecting it again brings the run back. The Investigation and its page name every run left out this way.

**Its results are simulated.** This project wrote both the failures and the detectors that look for them, so the score below shows that the ranker does what it was designed to do. On events recorded from a real Airflow, with 12 faults put in by hand, only 4 could be judged and 3 of those ranked first ([recorded result](EVALUATION_STRATEGY.md#pipeline-autopsy-on-recorded-airflow-events)). No natural incident has been scored. Release 0.2.0 reports each set apart: `chinook_daily` [development](../reports/autopsy/v0.2.0/chinook_daily/development/autopsy_evaluation.json) and [holdout](../reports/autopsy/v0.2.0/chinook_daily/holdout/autopsy_evaluation.json), `chinook_marts` [development](../reports/autopsy/v0.2.0/chinook_marts/development/autopsy_evaluation.json) and [holdout](../reports/autopsy/v0.2.0/chinook_marts/holdout/autopsy_evaluation.json), the [recorded Airflow runs](../reports/autopsy/v0.2.0/recorded/recorded.json), and the [worked example](../reports/autopsy/v0.2.0/demo/investigation.json).

```sh
uv run datafoundry autopsy simulate --scenario late-input-invoices --out ~/autopsy/runs  # 7 healthy runs and the failing one
uv run datafoundry autopsy ingest ~/autopsy/runs/healthy-01.jsonl   # stores a WorkflowRun (repeat for each file)
uv run datafoundry autopsy investigate <workflow-run-id>           # ranks Suspects; prints the top 3
uv run datafoundry autopsy investigations                          # every Investigation, newest first
uv run datafoundry autopsy report <investigation-id>               # investigation.json and investigation.html
uv run datafoundry autopsy recovery-plan <investigation-id>        # which Jobs to fix and rerun, in order; advice nobody has checked
uv run datafoundry autopsy incidents datafoundry.autopsy.chinook   # failures grouped by their top Suspect
uv run datafoundry autopsy verdict <investigation-id> <node> accept  # a person's judgement; the ranking never changes
uv run datafoundry autopsy narrate <investigation-id>              # optional: Ollama explains the top 3
uv run datafoundry autopsy eval                                    # 126 cases and 15 healthy controls
uv run datafoundry autopsy eval --workflow chinook_marts           # a second pipeline, 189 cases, scored apart
```

In the worked example most of the day's invoice files arrive late, so the sales join comes out short. Blaming the symptom names `join_sales`; the ranker names `ingest_invoices`, with the missing files and its short row count as Evidence. On the simulated benchmark the ranker scores AC@1 1.00 on development and on the holdout. It flags none of 15 healthy controls on development and 1 of 25 on the holdout. Three scenarios show the symptom before the cause; there, blaming the earliest anomaly scores 0.86 and blaming the symptom 0.24 ([ticket 211](../.wayfinder/211-pa-symptom-first-cases.md)). **The second pipeline is harder.** `chinook_marts` has a shared dimension, a fan-out and retried Jobs, and also damages as little as 5% of the rows. There the ranker scores AC@1 0.86 and AC@3 0.86, which misses the bar of 0.90 for AC@3; every miss is at the smallest size. On its holdout AC@1 is 0.95, and 4 of 25 healthy controls are flagged, which misses the bar of 0.10 for false positives ([results](EVALUATION_STRATEGY.md#the-second-pipeline-s43)). `simulate` and `eval` take `--source <file>` to run on a Data Mirage copy of Chinook instead ([ticket 219](../.wayfinder/219-pa-mirage-copies.md)). They also take `--check-step`: Schema Archaeologist then analyses each join's tables, and the Evidence in `investigation.json` names the Relationship whose references broke. The ranking does not improve, the pages do not show the claim on the simulated failures, and `eval` takes about 2.4 times as long ([results](EVALUATION_STRATEGY.md#the-check-step-issue-83)).

**Events from Airflow.** Point Airflow's OpenLineage provider at the file transport with `append` on, then split the file into one per DAG run and ingest each:

```ini
[openlineage]
namespace = airflow
transport = {"type": "file", "log_file_path": "/var/log/openlineage/events.jsonl", "append": true}
```

```sh
uv run datafoundry autopsy split /var/log/openlineage/events.jsonl --out ~/autopsy/airflow
```

Most Airflow operators emit no row counts or column statistics, so the row-count, null and orphan detectors have nothing to compare; `investigate` names every failure class whose detector had no input. A task that failed and was retried counts as its last attempt. `ingest` still refuses a run in which a task ran more than once for another reason, such as a mapped task. In a [recording of a real Airflow 3.4.1](EVALUATION_STRATEGY.md#pipeline-autopsy-on-recorded-airflow-events), Python tasks sent no schemas either, so only late starts and failed Jobs could be found. The retry rule was not part of that recording ([ticket 212](../.wayfinder/212-pa-external-sources.md)).

**Many DAGs, one namespace.** Airflow puts every DAG of an instance in the one `namespace` set above. DataFoundry tells them apart by the DAG's name, so a run is compared only with earlier runs of its own DAG. `autopsy incidents airflow` lists the Incidents of every DAG in that namespace, each grouped on its own.

## ContractBreaker

ContractBreaker tests an HTTP service against its OpenAPI 3.0 or 3.1 contract. It runs the pinned Schemathesis 4.35.0 CLI behind an adapter ([ADR 0017](adr/0017-contractbreaker-runs-the-schemathesis-cli.md)), adds checks of its own (a GET changes nothing, a repeated PUT or DELETE has the same effect, the sample's declared invariant), and keeps each failing check per operation as a Violation, replayed three times before it is reported. On the sample service, one that needs state the run had made is also replayed from a clean start, after the run's earlier requests. It sends requests only to the shipped sample service, or to a service on this machine behind `--allow-local`, with safe methods only and within a budget ([ticket 310](../.wayfinder/310-cb-target-safety.md)).

```sh
uv run datafoundry contract run --defect book_title_server_error   # the sample service with one defect on
uv run datafoundry contract run --target http://127.0.0.1:8080 --spec openapi.json --allow-local
uv run datafoundry contract replay <violation-id>
uv run datafoundry contract report <run-id>        # contract_run.html, plus Schemathesis's junit.xml and pytest file
uv run datafoundry contract verdict <violation-id> accept   # accept: the service is wrong; reject: the contract or check is
uv run datafoundry contract eval                   # 18 defects, three seeds, against plain Schemathesis
```

Credentials and response bodies are never stored with a Violation. ContractBreaker 0.1.0 misses its pass bar on 4 of 7 development checks and 3 of 6 holdout checks. Detection is 0.65 on development (bar 0.90; plain Schemathesis 0.59) and 0.61 on the sealed holdout (plain Schemathesis 0.61). Most misses are results that did not reproduce on all three replays. There are no false positives on the clean service, and plain Schemathesis finds nothing ContractBreaker misses. See the [release reports](../reports/contract/v0.1.0/).

Since 0.1.0, a Violation that needs state the run had made is replayed again after the run's earlier requests, and the benchmark counts it when it reproduces every time. On the development defects that gives 0.98 with these cases and 0.65 without them (plain Schemathesis: 0.81 and 0.59). The run still misses the bar on 2 of 7 checks: one side result does not reproduce, and it takes 539 s against 120 s. See the [development run of 2026-12-24](../reports/contract/development-2026-12-24/contract_evaluation.html); the sealed holdout has not been run again.

## Intent Compiler

Intent Compiler turns an Intent, a typed list of 13 operations, into a Plan. It checks the Intent against a source's latest snapshot, compiles each Step to SQL with sqlglot and runs the Plan on in-memory DuckDB with the source attached read-only, within memory, time and row limits ([ADR 0018](adr/0018-intent-compiler-compiles-a-typed-ir.md)). No SQL written by a person or a model runs in the product. A Plan that exports runs only after a person approves its hash.

```sh
uv run datafoundry intent compile --source northwind --file late_orders.yaml   # prints the Plan's Steps, ID and hash
uv run datafoundry intent compile --source northwind --request "late orders per ship country"  # a local model writes it
uv run datafoundry intent approve <plan-id>
uv run datafoundry intent run <plan-id> --out ~/exports     # prints the first rows and the PlanRun's ID
uv run datafoundry intent plan <plan-id> --out ~/plan       # plan.json and plan.html
uv run datafoundry intent report <run-id>                   # plan_run.json and plan_run.html; no rows
```

An `export` Step writes `data.<format>` into a new folder under `--out`. Its `format` is `csv` (the default), `parquet`, `duckdb` or `sqlite`. The last two make a new database file with one table, `data`. DuckDB versions before 2.0 cannot open the `duckdb` one:

```yaml
- {name: saved, op: export, input: late_by_country, folder: late_orders, format: sqlite}
```

SQLite has fewer types. Whole numbers and floats stay numbers, decimals and dates are stored as text so that they stay exact, booleans become 0 and 1, and a float that is not a number becomes NULL. A whole number too large for 64 bits fails the run. Only a written Intent can ask for a database file, not a `--request`.

With `--request`, the pinned local model (`qwen3:8b` in Ollama) writes the Intent as JSON held to a schema narrowed to the source, or refuses. Its Plan always needs an Approval. `intent eval --reference` runs the ceiling, each reference Intent compiled and run twice with no model, in CI. `intent eval` without it scores the model on 40 development cases over Northwind, beside a text-to-SQL baseline whose SQL is run only inside the evaluation, under the guards of [ADR 0019](adr/0019-evaluation-runs-baseline-sql-under-guards.md).

Intent Compiler 0.1.0 misses its pass bar on development and on the holdout: `qwen3:8b` reaches 0.68 and 0.67 outcome accuracy (bars 0.80 and 0.70) and 0.54 and 0.45 execution match (bars 0.70 and 0.60). Nothing ran without an Approval, and every reference Intent passes the ceiling. See the [release reports](../reports/intent/v0.1.0/).

Intent Compiler 0.2.0 ships prompt version 2, written from those development misses. It meets the bar on development, 0.90 outcome accuracy and 0.86 execution match, and misses it on a new sealed holdout written for this release: 0.67 and 0.45 (bars 0.70 and 0.60). The prompt fits the cases it was tuned on and does not carry over; the text-to-SQL baseline matched 10 of the holdout's 11 results to its 5. Nothing ran without an Approval. See the [release reports](../reports/intent/v0.2.0/).

## The web page and API

`datafoundry serve` runs a local HTTP API over the same app state and serves the web page in `apps/web` at `http://127.0.0.1:8000/`. The page opens on an Overview: each source with the claims that wait for a Verdict in its latest run, and the ten latest executions of any module. Review shows a run's claims that have no Verdict yet, undecided ones included, least certain first, each with its Evidence, to accept or reject in place. Its tabs list the sources, runs, synthetic datasets, Investigations, ContractRuns with their Violations, and Plans. Every row opens its record, whose address you can copy or reload. Review also shows the run's accepted claims as Mermaid, DBML or SQL. Plans holds a form that builds an Intent: choose a table, joins the source's Relationships allow, filters, measures and groups, save the text as `intent.yaml`, and run the `intent compile` command it shows. The form checks and runs nothing itself. The built page is in the repository, so Node.js is needed only to change it (`npm ci` and `npm run build` in `apps/web`):

```sh
uv run datafoundry demo             # the page on a bundled sample, in memory: no app database
uv run datafoundry serve            # http://127.0.0.1:8000/ (--port to change, --web for another build)
```

`demo` analyzes a bundled copy of [Chinook](https://github.com/lerocha/chinook-database) (MIT) with its declared keys removed, using the model that never trained on it. It keeps nothing: Ctrl+C forgets its Verdicts. `--port` changes the port and `--no-browser` leaves the browser closed.

The API answers this machine only and has no login. Every write carries a per-process token that only the served page holds, and the page runs under a strict Content Security Policy ([ticket 019](../.wayfinder/019-local-http-api.md), [ADR 0015](adr/0015-local-http-api-without-authentication.md)). Do not run it on a machine you share. For page development, `npm run dev` serves the page at `http://127.0.0.1:5173` through a proxy to the API; that page can browse but not post a Verdict.

## Status and storage

```sh
uv run datafoundry status                 # what is configured, what waits for a Verdict, the latest executions
uv run datafoundry storage list           # the folders on this machine, with their size
uv run datafoundry storage clear logs --older-than 90
uv run datafoundry storage clear benchmarks
```

`status` says whether the app database and each source's password variable are set, never what they hold, and where the local app state is when it is in use. `storage clear` lists what it would delete and asks; `--yes` skips the question, and `--older-than` is 30 days unless you say otherwise. For `benchmarks` it deletes only the prepared public databases, which the next `eval` makes again without a download. Downloads and holdouts stay. It never touches the app database, the local app state, a report or a dataset.

## The local app state

When `DATAFOUNDRY_DATABASE_URL` is not set, Schema Archaeologist keeps its sources, snapshots, runs and Verdicts in one file for each user, `state.db`. The first command makes it, and says where it is and what it holds.

| System | Folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\DataFoundry` |
| macOS | `~/Library/Application Support/DataFoundry` |
| Linux | `$XDG_DATA_HOME/datafoundry`, or `~/.local/share/datafoundry` |

- Set `DATAFOUNDRY_STATE_DIR` to keep it in another folder. Use a folder on a local disk, not a network drive.
- `serve` and `status` work from the file. The other four modules need PostgreSQL: their commands say so, and their lists are empty.
- When `DATAFOUNDRY_DATABASE_URL` is set, PostgreSQL is used and the file is left alone. Nothing moves state between the two: sources and Verdicts in one are not in the other. `generate` and the `intent` commands start from a source in PostgreSQL, so register and analyze it there first.
- A new version of DataFoundry upgrades an older file by itself. It first saves a copy beside it, `state-v<version>-<time>.db`, and prints both paths. To go back to the version before, put that copy in the place of `state.db`. An older DataFoundry refuses a newer file and does not change it.
- `storage list` shows the file and its copies. DataFoundry never deletes them. To start again, delete `state.db` while no DataFoundry command is running.
- The file holds the names of tables and columns, the notes of Verdicts and, without `--no-values`, each column's minimum and maximum value. So do its copies.

## Logs and data

Each command writes a JSONL log to `~/.datafoundry/logs` (set `DATAFOUNDRY_LOG_DIR` to move it). Logs are never deleted unless you run `storage clear logs`, and they contain asset and column names; delete the directory to remove them. Reports and evaluations go under `~/.datafoundry/` unless you pass `--out`.
