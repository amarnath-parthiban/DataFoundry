# DataFoundry

DataFoundry is a local-first workbench for the data you inherit. It finds the keys and relationships nobody wrote down, makes a synthetic copy you can share, ranks what broke a pipeline, tests an API against its contract, and turns a question into a plan you approve before it runs.

It runs on your machine at no cost. Every module works without an LLM. Where a local model helps, its answer is checked against the evidence before it is kept, and every module is measured against benchmarks with known answers. Each release reports where it misses its own bar.

![A Schema Archaeologist run report for stripped Pagila: the inferred relationship graph, a confidence threshold, one Relationship's Evidence and the rivals it beat, then the evaluation page's pass bar, per-database F1 against baselines, and calibration plot.](reports/v0.2.0/demo.gif)

**[Release reports](https://amarnath-parthiban.github.io/DataFoundry/)**: every evaluation, sample report and worked example, served from [`reports/`](reports/). Each page loads only files from this site and fetches nothing from another host.

## Modules

<!-- scorecard:start -->
| Module | Latest release | Development set | Sealed holdout | Main measure |
| --- | --- | --- | --- | --- |
| [Schema Archaeologist](https://amarnath-parthiban.github.io/DataFoundry/modules/schema-archaeologist.html) | [0.2.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/sa-v0.2.0), 30 November 2026 | 5 of 7 checks met | measured, no bar | Relationship precision 0.95, Relationship recall 0.80 (development) |
| [Data Mirage](https://amarnath-parthiban.github.io/DataFoundry/modules/data-mirage.html) | [0.1.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/dm-v0.1.0), 2 December 2026 | 3 of 5 checks met | none exists | Databases that meet every bar 3 of 5, Lowest column fidelity 0.91 (development) |
| [Intent Compiler](https://amarnath-parthiban.github.io/DataFoundry/modules/intent-compiler.html) | [0.2.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/ic-v0.2.0), 18 December 2026 | 4 of 4 checks met | 2 of 4 checks met | Outcome accuracy 0.67, Execution match 0.45 (holdout) |
| [ContractBreaker](https://amarnath-parthiban.github.io/DataFoundry/modules/contract-breaker.html) | [0.1.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/cb-v0.1.0), 10 December 2026 | 3 of 7 checks met | 3 of 6 checks met | Defects found 0.61, Plain Schemathesis 0.61 (holdout, simulated) |
| [Pipeline Autopsy](https://amarnath-parthiban.github.io/DataFoundry/modules/pipeline-autopsy.html) | [0.1.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/pa-v0.1.0), 23 December 2026 | 5 of 5 checks met | 5 of 5 checks met | Cause ranked first (AC@1) 1.00, Failure class named right 0.97 (holdout, simulated) |
<!-- scorecard:end -->

| Module | What it does | Latest release | Measured |
| --- | --- | --- | --- |
| [Schema Archaeologist](#schema-archaeologist) | Infers Keys and Relationships from the data in an undocumented database, each with a calibrated confidence and its Evidence | 0.2.0 | Relationship precision 0.95, recall 0.80; holdout 8 of 8 Relationships. Misses 2 of 7 bar checks |
| [Data Mirage](#data-mirage) | Generates a synthetic relational copy and measures its fidelity and privacy risk | 0.1.0 | Passes on 3 of 5 databases; misses the rare-copy rate on AdventureWorks and one Northwind seed |
| [Pipeline Autopsy](#pipeline-autopsy) | Ranks the likely root causes of a failed pipeline run from OpenLineage events | 0.1.0 | Simulated runs only: AC@1 1.00 on 126 cases and on the holdout, which has 1 false positive in 25 healthy controls. Not measured on real incidents |
| [ContractBreaker](#contractbreaker) | Tests an HTTP service against its OpenAPI contract with Schemathesis and checks of its own | 0.1.0 | Detection 0.65 on development defects (plain Schemathesis 0.59). Misses 4 of 7 bar checks |
| [Intent Compiler](#intent-compiler) | Compiles a typed Intent, written or proposed by a local model, into a Plan that runs only after approval | 0.2.0 | Development met (outcome accuracy 0.90). Holdout missed: 0.67 and execution match 0.45. Nothing ran without an Approval |

The modules share one app database, one CLI (`datafoundry`), and one vocabulary ([GLOSSARY.md](GLOSSARY.md)). A person's Verdict (accept or reject) is recorded on claims, Suspects and Violations alike, and never silently retrains anything.

## How it is built

- **Local and read-only.** Sources are opened read-only. A source URL never holds a password: you name the environment variable that does. The HTTP API listens on `127.0.0.1` only.
- **Evidence, not assertions.** Every Key, Relationship, Suspect and Violation keeps the measurements it rests on. Reports show them.
- **Deterministic core, optional model.** Inference, generation, ranking and testing are statistical or rule-based. Ollama, when present, only narrates or proposes, and its output is validated before use ([AI engineering](docs/AI_ENGINEERING.md)).
- **Measured.** Each module has a versioned benchmark, a versioned pass bar and a sealed holdout opened once per release ([evaluation strategy](docs/EVALUATION_STRATEGY.md)). A release that misses its bar says so.
- **Immutable history.** Snapshots, runs, datasets and events are never overwritten.

The design decisions are in [`.wayfinder/`](.wayfinder/000-map.md) and [`docs/adr/`](docs/adr/). How the code fits together is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), and what it defends against is in [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Docker. On Windows, run Docker Engine inside WSL2.

```sh
git clone https://github.com/amarnath-parthiban/DataFoundry.git
cd DataFoundry
uv sync
uv run datafoundry --version
```

Several worked examples run in memory and need no database:

```sh
uv run python scripts/demo_autopsy.py ~/autopsy-demo            # a late input, found and explained
uv run python scripts/demo_contractbreaker.py ~/contract-demo   # a defect, found, replayed and reported
uv run python scripts/demo_mirage.py ~/mirage-demo/chinook chinook  # infer, generate, infer again
```

Everything else keeps its state in PostgreSQL:

1. Copy `.env.example` to `.env` and set both passwords.
2. Run `docker compose up -d`. On Windows, run it inside WSL2 and keep a WSL terminal open: WSL stops the VM, and PostgreSQL with it, when no session is left.
3. Create the app database's tables:

   ```sh
   export DATAFOUNDRY_DATABASE_URL=postgresql+psycopg://datafoundry:<password>@127.0.0.1:5432/datafoundry
   uv run alembic upgrade head
   ```

Use `127.0.0.1` rather than `localhost`: on Windows, `localhost` tries IPv6 first and stalls.

## Schema Archaeologist

Register a source, snapshot its structure, and analyze it. The analysis infers Keys and Relationships blind to the declared constraints, then reconciles with them and raises Findings where the data disagrees.

```sh
uv run datafoundry source add chinook sqlite:///path/to/chinook.db
uv run datafoundry source add pagila postgresql://datafoundry_reader@127.0.0.1:5432/pagila --password-env PAGILA_PASSWORD
# also mysql:// (or mariadb://), duckdb:///path/to/shop.duckdb, and files:///path/to/folder,
# where each .parquet or .csv file in the folder is one table; a MySQL or MariaDB server on another
# machine needs --allow-remote, since its certificate is not verified
PAGILA_PASSWORD=... uv run datafoundry snapshot take pagila   # prints the snapshot ID, created or unchanged
uv run datafoundry snapshot diff <old-snapshot-id> <new-snapshot-id>
uv run datafoundry analyze chinook          # prints the AnalysisRun ID and its status
uv run datafoundry report <run-id>          # run.json and run.html: the graph, each claim's Evidence and rivals
uv run datafoundry run diff <old-run-id> <new-run-id>   # claims added, removed or changed: diff.json and diff.html
uv run datafoundry verdict reject <claim-id> --note "coincidental overlap"   # or accept
uv run datafoundry export <run-id> --validate sqlite:///scratch.db   # accepted claims as DDL, tried on an empty scratch database
uv run datafoundry export <run-id> --format mermaid --min-confidence 0.8   # or dbml
```

Each list prints a table, newest first, or JSON with `--json`: `source list`, `snapshot list --source <name>`, `run list --source <name>`. URLs are shown without their query string and never with a password.

- `analyze` works on the source's latest snapshot and refuses to run if the structure has changed since.
- A rejected claim is not selected again in later runs of that source: a rival can win instead, and the report shows the rejected one among its rivals. A rejected Key also takes out the Relationships that reference it. A later accept undoes a reject.
- `analyze` also keeps the Keys and Relationships it nearly selected, as undecided claims. `report` lists them with their Evidence and the reason, apart from the selected ones, and `verdict accept` or `verdict reject` works on them too. Until you accept one, no other module uses it, and `export` leaves it out in any case.
- `export` writes DDL for PostgreSQL and SQLite sources, and DBML or Mermaid for any. It never touches the source. `--validate` creates the snapshot's tables in an empty scratch database of the same kind, applies the DDL and rolls it all back. A Relationship whose values have orphans is not exported; its Finding is printed instead. SQLite cannot add a constraint to an existing table, so its DDL rebuilds each table: apply it to a copy.
- `analyze --narrate` asks a local Ollama model (`qwen3:8b`, pinned by digest) to explain each selected Relationship. An explanation is kept only if every number and name in it is in the Evidence; without Ollama the run completes without one.

**Evaluation.** `uv run datafoundry eval` trains and scores leave-one-database-out on Chinook, TPC-H, Northwind, Pagila, AdventureWorks and employees, with dirty variants and a feature ablation, and writes `evaluation.html`. It downloads each pinned benchmark on first use and generates TPC-H locally. The PostgreSQL dumps need `DATAFOUNDRY_BENCHMARK_DATABASE_URL` set to a server's maintenance database; without it, use `--engine sqlite` with Chinook and TPC-H.

Release 0.2.0 misses its pass bar on 2 of 7 checks: pooled Relationship recall 0.80 and Key recall 0.82, against 0.85 each. Relationship precision is 0.95, the expected calibration error 0.008, and the weakest database's Relationship F1 0.84. On the sealed CTU Financial holdout, scored once, it found 8 of 8 Keys and 8 of 8 Relationships with no false positives. See the [0.2.0 evaluation](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/evaluation.html) and sample reports for [clean](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/pagila-clean/run.html) and [dirty](https://amarnath-parthiban.github.io/DataFoundry/v0.2.0/pagila-dirty/run.html) Pagila.

## Data Mirage

Generate a synthetic copy from an AnalysisRun. Data Mirage fits a Gaussian copula per table on 80% of the rows, keeps every Key and Relationship intact, and measures fidelity against an independent-marginals baseline and privacy risk against the held-out 20%. Its pages show aggregates only, never rows.

```sh
uv run datafoundry generate <run-id> --seed 1                       # a SQLite copy and its JSON record; prints the dataset ID
uv run datafoundry generate <run-id> --out-format parquet --out out/pagila
uv run datafoundry generate <run-id> --scale 10                     # ten times the rows; lookup tables keep theirs
PGPASSWORD=... uv run datafoundry generate <run-id> --out-format postgresql \
  --out postgresql+psycopg://datafoundry@127.0.0.1:5432/pagila_synthetic   # creates a new database, never an existing one
uv run datafoundry generate <run-id> --series nightly                # the series' next DatasetVersion
uv run datafoundry dataset report <dataset-id>                       # dataset.json and dataset.html
uv run datafoundry dataset diff <old-id> <new-id>                    # lineage, config, row counts, fidelity and privacy deltas
uv run datafoundry dataset eval                                      # six benchmarks, three seeds each
```

- The same seed gives the same file. The privacy measurements are not a privacy guarantee: see the [threat model](docs/THREAT_MODEL.md).
- SDV is an optional generator for comparison, never a core dependency ([ADR 0011](docs/adr/0011-sdv-as-an-optional-generator.md)). It is under the Business Source License 1.1, not an open-source licence: `uv sync --extra sdv` accepts its terms. On seeds 0 to 2 it passes the bar on 2 of 5 databases to the copula's 3, copies rare combinations more often and takes about twice as long ([comparison](reports/mirage/sdv-comparison/comparison.md)).
- An experimental generator adds differentially private noise to the modelled columns' value shares and rank correlations: `generate <run-id> --generator dp --epsilon 2`. What it does not cover is listed in [ADR 0013](docs/adr/0013-dp-generator-stays-an-experiment.md); its curves are in [`reports/mirage/dp-experiment/`](reports/mirage/dp-experiment/curves.md).

Data Mirage 0.1.0 misses its pass bar on 2 of 5 databases, both on the rare-copy rate: AdventureWorks in every seed and Northwind in one of three. On seed 0, every inferred Relationship of Chinook (9), TPC-H (10) and Pagila (18) comes back when Schema Archaeologist analyzes the copy. See the [synthetic Pagila page](https://amarnath-parthiban.github.io/DataFoundry/mirage/v0.1.0/pagila/dataset/dataset.html) and the [round trip](https://amarnath-parthiban.github.io/DataFoundry/mirage/v0.1.0/pagila/round_trip.txt).

## Pipeline Autopsy

Pipeline Autopsy reads a pipeline's OpenLineage events and ranks its lineage nodes as Suspects against the pipeline's earlier healthy runs. Each Suspect cites the events its Evidence rests on. A simulated Chinook pipeline, with 21 Failure scenarios to inject, is built in.

**What it cannot diagnose.** Wrong values whose counts and null shares look normal; a cause outside the lineage, such as expired credentials; a failure before there are five healthy runs to compare with; and, unless the producer sends statistics facets, fewer rows, more nulls or broken references. Most producers send none ([ticket 212](.wayfinder/212-pa-external-sources.md)). A Suspect that ranks first is where to look first, not a proven cause.

**Its results are simulated.** This project wrote both the failures and the detectors that look for them, so the score below shows that the ranker does what it was designed to do. No evaluation on recorded incidents exists yet. Release 0.1.0: [development](reports/autopsy/v0.1.0/development/autopsy_evaluation.json), [holdout](reports/autopsy/v0.1.0/holdout/autopsy_evaluation.json), and the [worked example](reports/autopsy/v0.1.0/demo/investigation.json).


```sh
uv run datafoundry autopsy simulate --scenario late-input-invoices --out ~/autopsy/runs  # 7 healthy runs and the failing one
uv run datafoundry autopsy ingest ~/autopsy/runs/healthy-01.jsonl   # stores a WorkflowRun (repeat for each file)
uv run datafoundry autopsy investigate <workflow-run-id>           # ranks Suspects; prints the top 3
uv run datafoundry autopsy investigations                          # every Investigation, newest first
uv run datafoundry autopsy report <investigation-id>               # investigation.json and investigation.html
uv run datafoundry autopsy incidents datafoundry.autopsy.chinook   # failures grouped by their top Suspect
uv run datafoundry autopsy verdict <investigation-id> <node> accept  # a person's judgement; the ranking never changes
uv run datafoundry autopsy narrate <investigation-id>              # optional: Ollama explains the top 3
uv run datafoundry autopsy eval                                    # 126 cases and 15 healthy controls
```

In the worked example most of the day's invoice files arrive late, so the sales join comes out short. Blaming the symptom names `join_sales`; the ranker names `ingest_invoices`, with the missing files and its short row count as Evidence. On the simulated benchmark the ranker scores AC@1 1.00 with no false positives on healthy controls. Three scenarios show the symptom before the cause; there, blaming the earliest anomaly scores 0.86 and blaming the symptom 0.24 ([ticket 211](.wayfinder/211-pa-symptom-first-cases.md)). `simulate` and `eval` take `--source <file>` to run on a Data Mirage copy of Chinook instead ([ticket 219](.wayfinder/219-pa-mirage-copies.md)).

**Events from Airflow.** Point Airflow's OpenLineage provider at the file transport with `append` on, then split the file into one per DAG run and ingest each:

```ini
[openlineage]
namespace = airflow
transport = {"type": "file", "log_file_path": "/var/log/openlineage/events.jsonl", "append": true}
```

```sh
uv run datafoundry autopsy split /var/log/openlineage/events.jsonl --out ~/autopsy/airflow
```

Most Airflow operators emit no row counts or column statistics, so the row-count, null and orphan detectors have nothing to compare; `investigate` names every failure class whose detector had no input. A task that retries runs twice in one DAG run, and `ingest` refuses such a run. This was tested on a hand-built file in the provider's documented shape, not a recording from a real Airflow run ([ticket 212](.wayfinder/212-pa-external-sources.md)).

## ContractBreaker

ContractBreaker tests an HTTP service against its OpenAPI 3.0 or 3.1 contract. It runs the pinned Schemathesis 4.35.0 CLI behind an adapter ([ADR 0017](docs/adr/0017-contractbreaker-runs-the-schemathesis-cli.md)), adds checks of its own (a GET changes nothing, a repeated PUT or DELETE has the same effect, the sample's declared invariant), and keeps each failing check per operation as a Violation, replayed three times before it is reported. On the sample service, one that needs state the run had made is also replayed from a clean start, after the run's earlier requests. It sends requests only to the shipped sample service, or to a service on this machine behind `--allow-local`, with safe methods only and within a budget ([ticket 310](.wayfinder/310-cb-target-safety.md)).

```sh
uv run datafoundry contract run --defect book_title_server_error   # the sample service with one defect on
uv run datafoundry contract run --target http://127.0.0.1:8080 --spec openapi.json --allow-local
uv run datafoundry contract replay <violation-id>
uv run datafoundry contract report <run-id>        # contract_run.html, plus Schemathesis's junit.xml and pytest file
uv run datafoundry contract verdict <violation-id> accept   # accept: the service is wrong; reject: the contract or check is
uv run datafoundry contract eval                   # 18 defects, three seeds, against plain Schemathesis
```

Credentials and response bodies are never stored with a Violation. ContractBreaker 0.1.0 misses its pass bar on 4 of 7 development checks and 3 of 6 holdout checks. Detection is 0.65 on development (bar 0.90; plain Schemathesis 0.59) and 0.61 on the sealed holdout (plain Schemathesis 0.61). Most misses are results that did not reproduce on all three replays. There are no false positives on the clean service, and plain Schemathesis finds nothing ContractBreaker misses. See the [release reports](reports/contract/v0.1.0/).

Since 0.1.0, a Violation that needs state the run had made is replayed again after the run's earlier requests, and the benchmark counts it when it reproduces every time. On the development defects that gives 0.98 with these cases and 0.65 without them (plain Schemathesis: 0.81 and 0.59). The run still misses the bar on 2 of 7 checks: one side result does not reproduce, and it takes 539 s against 120 s. See the [development run of 2026-12-24](reports/contract/development-2026-12-24/contract_evaluation.html); the sealed holdout has not been run again.

## Intent Compiler

Intent Compiler turns an Intent, a typed list of 13 operations, into a Plan. It checks the Intent against a source's latest snapshot, compiles each Step to SQL with sqlglot and runs the Plan on in-memory DuckDB with the source attached read-only, within memory, time and row limits ([ADR 0018](docs/adr/0018-intent-compiler-compiles-a-typed-ir.md)). No SQL written by a person or a model runs in the product. A Plan that exports runs only after a person approves its hash.

```sh
uv run datafoundry intent compile --source northwind --file late_orders.yaml   # prints the Plan's Steps, ID and hash
uv run datafoundry intent compile --source northwind --request "late orders per ship country"  # a local model writes it
uv run datafoundry intent approve <plan-id>
uv run datafoundry intent run <plan-id> --out ~/exports     # prints the first rows and the PlanRun's ID
uv run datafoundry intent plan <plan-id> --out ~/plan       # plan.json and plan.html
uv run datafoundry intent report <run-id>                   # plan_run.json and plan_run.html; no rows
```

With `--request`, the pinned local model (`qwen3:8b` in Ollama) answers with one SQL query, or refuses. The query is translated into an Intent and dropped, never run; what does not fit the 13 operations is refused. Its Plan always needs an Approval. `intent eval --reference` runs the ceiling, each reference Intent compiled and run twice with no model, in CI. `intent eval` without it scores the model on 40 development cases over Northwind, beside a text-to-SQL baseline whose SQL is run only inside the evaluation, under the guards of [ADR 0019](docs/adr/0019-evaluation-runs-baseline-sql-under-guards.md).

Intent Compiler 0.1.0 misses its pass bar on development and on the holdout: `qwen3:8b` reaches 0.68 and 0.67 outcome accuracy (bars 0.80 and 0.70) and 0.54 and 0.45 execution match (bars 0.70 and 0.60). Nothing ran without an Approval, and every reference Intent passes the ceiling. See the [release reports](reports/intent/v0.1.0/).

Intent Compiler 0.2.0 ships prompt version 2, written from those development misses. It meets the bar on development, 0.90 outcome accuracy and 0.86 execution match, and misses it on a new sealed holdout written for this release: 0.67 and 0.45 (bars 0.70 and 0.60). The prompt fits the cases it was tuned on and does not carry over; the text-to-SQL baseline matched 10 of the holdout's 11 results to its 5. Nothing ran without an Approval. See the [release reports](reports/intent/v0.2.0/).

## The web page and API

`datafoundry serve` runs a local HTTP API over the same app state and serves the web page in `apps/web` at `http://127.0.0.1:8000/`. The page opens on a review desk: the latest analysis run's claims that have no Verdict yet, undecided ones included, least certain first, each with its Evidence, to accept or reject in place. Its tabs list the sources, runs, synthetic datasets, Investigations, ContractRuns with their Violations, and Plans. Every row opens its record, whose address you can copy or reload. Build it once; it needs Node.js:

```sh
cd apps/web && npm ci && npm run build && cd ../..
uv run datafoundry serve            # http://127.0.0.1:8000/ (--port to change, --web for another build)
```

The API answers this machine only and has no login. Every write carries a per-process token that only the served page holds, and the page runs under a strict Content Security Policy ([ticket 019](.wayfinder/019-local-http-api.md), [ADR 0015](docs/adr/0015-local-http-api-without-authentication.md)). Do not run it on a machine you share. For page development, `npm run dev` serves the page at `http://127.0.0.1:5173` through a proxy to the API; that page can browse but not post a Verdict.

## Logs and data

Each command writes a JSONL log to `~/.datafoundry/logs` (set `DATAFOUNDRY_LOG_DIR` to move it). Logs are never rotated or deleted, and they contain asset and column names; delete the directory to remove them. Reports and evaluations go under `~/.datafoundry/` unless you pass `--out`.

## Development

The commands for linting, type checking, boundary contracts and tests are in [CLAUDE.md](CLAUDE.md#commands); `uv run python scripts/verify.py` runs all of them plus an end-to-end CLI run ([verification](docs/VERIFICATION.md)). Tests that need PostgreSQL run when `DATAFOUNDRY_TEST_DATABASE_URL` is set. Every change meets the [definition of done](docs/DEFINITION_OF_DONE.md), and releases follow [docs/RELEASE.md](docs/RELEASE.md).

## License

[MIT](LICENSE). The optional `sdv` extra installs SDV, which is under the Business Source License 1.1.
