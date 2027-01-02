# DataFoundry

**A local workbench for the data systems you inherit.** It works out an undocumented schema, writes a synthetic copy of it, turns a question into a plan you approve, tests an API against its contract, and ranks what broke a pipeline.

Five modules share one command line, one app database and one rule: every answer keeps the evidence behind it. DataFoundry runs on your machine at no cost, and every module works without an LLM. Each release is scored on cases with known answers, and it says where it misses.

**[Website](https://amarnath-parthiban.github.io/DataFoundry/)** | **[Scorecard](https://amarnath-parthiban.github.io/DataFoundry/scorecard.html)** | **[Quick start](#quick-start)** | **[Architecture](docs/ARCHITECTURE.md)**

![A Schema Archaeologist report on Pagila with its declared keys removed: the inferred relationship graph, a confidence threshold, one Relationship's Evidence and the rivals it beat, then the evaluation page with its pass bar and calibration plot.](reports/v0.2.0/demo.gif)

## Contents

- [The problems it works on](#the-problems-it-works-on)
- [The five modules](#the-five-modules)
- [How the modules relate](#how-the-modules-relate)
- [Engineering principles](#engineering-principles)
- [Results](#results)
- [Demonstrations](#demonstrations)
- [Technology](#technology)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Using each module](#using-each-module)
- [How it is evaluated](#how-it-is-evaluated)
- [Limitations](#limitations)
- [Status and roadmap](#status-and-roadmap)
- [Development](#development)
- [License](#license)

## The problems it works on

Data work often starts with a system somebody else left. Each question below has a quick answer, and each quick answer has a gap.

| Question | The quick answer | Where it falls short |
| --- | --- | --- |
| What is in this database, and what points to what? | Match column names, or test which values are contained in which | Names drift, and small integers are contained in almost everything |
| Can I work with production-shaped data without production? | Generate each column on its own | Every column looks right, and the ties between columns and tables are gone |
| Can I trust a query that a model wrote? | Run the SQL it gives you | It is often right, and nothing tells you when it is not |
| Does this API still keep its contract? | Fuzz it from its OpenAPI document | A failure nobody can repeat gets closed as flaky |
| What broke last night's run? | Blame the step that failed, or the first odd one | The step that looks worst is often where the damage shows, not where it began |

The quick answers are the baselines each module is measured against. On some measures a quick answer still wins, and the [results](#results) say which.

## The five modules

| Module | Takes | Gives |
| --- | --- | --- |
| **[Schema Archaeologist](docs/USAGE.md#schema-archaeologist)** | A PostgreSQL, MySQL, MariaDB, SQLite or DuckDB database, or a folder of CSV and Parquet files | Keys and Relationships, each with a calibrated confidence, its Evidence and the rivals it beat. Findings where the data disagrees with the declared schema |
| **[Data Mirage](docs/USAGE.md#data-mirage)** | An analyzed source | A synthetic relational copy that keeps every Key and Relationship, with its fidelity and privacy risk measured |
| **[Intent Compiler](docs/USAGE.md#intent-compiler)** | A typed Intent of 13 operations, written by you or proposed by a local model | A Plan checked against the schema, compiled to SQL and run read-only. Exports, and every Plan a model proposed, need your Approval |
| **[ContractBreaker](docs/USAGE.md#contractbreaker)** | An OpenAPI document and a service on this machine | Violations with the request that caused them, each replayed three times, plus a pytest file |
| **[Pipeline Autopsy](docs/USAGE.md#pipeline-autopsy)** | OpenLineage events of one failed run and at least five healthy ones | Suspects ranked by likely cause, each with the metrics that moved |

What sets them apart from a script or a chatbot:

- Schema Archaeologist infers **blind to the declared constraints**, then compares. That is what lets it be scored, and what finds a declared key that the data breaks.
- Data Mirage reports **risk measured against held-out rows**, not a claim of privacy.
- Intent Compiler treats the model as a **front end to a compiler**. The model proposes a typed Intent, never SQL to run, and it passes the same checks as one you write.
- ContractBreaker **wraps an established engine**, Schemathesis, and spends its own effort on replay and evidence.
- Pipeline Autopsy marks down a node whose trouble **an upstream node already explains**.

## How the modules relate

They complement each other. They are not a pipeline: use one, or all five, in any order.

```mermaid
flowchart LR
    subgraph base["One command line, app database, vocabulary, report format and review page"]
        SA[Schema Archaeologist]
        DM[Data Mirage]
        IC[Intent Compiler]
        PA[Pipeline Autopsy]
        CB[ContractBreaker]
    end

    SA -->|SchemaGraph and profiles| DM
    SA -->|snapshots, SchemaGraph, accepted Keys| IC
    IC -->|OpenLineage events of each run| PA
    DM -.->|a copy to break on purpose| PA
    DM -.->|the copy, analyzed again| SA
```

Solid arrows are data one module hands to another in normal use. Dotted arrows are used for testing. ContractBreaker exchanges no data with the others: it tests HTTP APIs, and shares only the common base. Every arrow here is built. A schema analysis as a check step inside a pipeline is planned ([issue 83](https://github.com/amarnath-parthiban/DataFoundry/issues/83)).

## Engineering principles

Each is a decision with a cost. The records are in [`docs/adr/`](docs/adr/) and [`.wayfinder/`](.wayfinder/000-map.md).

| Decision | What it buys | What it costs |
| --- | --- | --- |
| Rules and statistics decide, and a model only proposes | Everything works with no model running, and a model's answer is kept only after it passes checks ([AI engineering](docs/AI_ENGINEERING.md)) | Fewer questions are understood than a free-form model would attempt |
| Every claim carries its Evidence | A person can check a claim, and give a Verdict on it | There is more to read than a yes or a no |
| Sources are opened read-only | A database you register is never changed | DataFoundry exports a fix, and you apply it |
| History is append-only, enforced by database triggers | A past result cannot be rewritten | The app database only grows |
| One program with checked import boundaries, not services | One install, one transaction, no network between parts | Modules cannot be scaled apart |

## Results

This table is generated from the release reports in [`reports/`](reports/), so it cannot disagree with them. "Checks" are the thresholds of the module's own versioned pass bar. For Data Mirage a check is one database that must meet every threshold.

<!-- scorecard:start -->
| Module | Latest release | Development set | Sealed holdout |
| --- | --- | --- | --- |
| [Schema Archaeologist](https://amarnath-parthiban.github.io/DataFoundry/modules/schema-archaeologist.html) | [0.2.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/sa-v0.2.0), 30 November 2026 | 5 of 7 checks met | measured, no bar |
| [Data Mirage](https://amarnath-parthiban.github.io/DataFoundry/modules/data-mirage.html) | [0.1.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/dm-v0.1.0), 2 December 2026 | 3 of 5 checks met | none exists |
| [Intent Compiler](https://amarnath-parthiban.github.io/DataFoundry/modules/intent-compiler.html) | [0.2.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/ic-v0.2.0), 18 December 2026 | 4 of 4 checks met | 2 of 4 checks met |
| [ContractBreaker](https://amarnath-parthiban.github.io/DataFoundry/modules/contract-breaker.html) | [0.1.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/cb-v0.1.0), 10 December 2026 | 3 of 7 checks met | 3 of 6 checks met |
| [Pipeline Autopsy](https://amarnath-parthiban.github.io/DataFoundry/modules/pipeline-autopsy.html) | [0.2.0](https://github.com/amarnath-parthiban/DataFoundry/releases/tag/pa-v0.2.0), 25 December 2026 | chinook_daily: 5 of 5 checks met; chinook_marts: 4 of 5 checks met | chinook_daily: 5 of 5 checks met; chinook_marts: 4 of 5 checks met |

| Module | Measure | Score | Simpler answers, same cases | Cases |
| --- | --- | --- | --- | --- |
| Schema Archaeologist | Relationship F1 | **0.87** | Match column names 0.15; Match values only 0.08 | [development](reports/v0.2.0/evaluation.html) |
| Data Mirage | Pair fidelity, mean of the databases' medians | **0.97** | Draw each column on its own 0.89 | [development](reports/mirage/v0.1.0/mirage_evaluation.json) |
| Intent Compiler | Execution match | **0.45** | The same model, writing SQL 0.91 | [holdout](reports/intent/v0.2.0/holdout/intent_evaluation.html) |
| ContractBreaker | Defects found | **0.61** | Plain Schemathesis 0.61 | [holdout, simulated](reports/contract/v0.1.0/holdout/contract_evaluation.html) |
| Pipeline Autopsy, chinook_daily | Cause ranked first (AC@1) | **1.00** | Blame the earliest anomaly 0.86; Blame the symptom 0.24; Pick at random 0.11 | [holdout, simulated](reports/autopsy/v0.2.0/chinook_daily/holdout/autopsy_evaluation.html) |
| Pipeline Autopsy, chinook_marts | Cause ranked first (AC@1) | **0.95** | Blame the earliest anomaly 0.72; Blame the symptom 0.17; Pick at random 0.09 | [holdout, simulated](reports/autopsy/v0.2.0/chinook_marts/holdout/autopsy_evaluation.html) |
<!-- scorecard:end -->

How to read it:

- There is no overall score. A schema's recall and an API's defect count do not add up to anything.
- **Simulated** means this project injected the defects or failures itself. On events from a real Airflow with 12 faults put in by hand, Pipeline Autopsy could judge 4 and ranked 3 first ([recorded result](docs/EVALUATION_STRATEGY.md#pipeline-autopsy-on-recorded-airflow-events)). On a second, harder simulated pipeline it misses one check on each set ([why](docs/EVALUATION_STRATEGY.md#the-second-pipeline-s43)). No natural pipeline incident and no third-party API has been scored.
- Schema Archaeologist's holdout for 0.2.0 found 8 of 8 Keys and 8 of 8 Relationships, but that set is retired: its 0.1.0 score had shaped the model. The table uses the development set instead.
- The [scorecard](https://amarnath-parthiban.github.io/DataFoundry/scorecard.html) has every release, check, interval and missed bar, one version that was scored and not released, and compares any two evaluations. Its data is in [`reports/scorecard.json`](reports/scorecard.json).

## Demonstrations

Each is a recorded run that you can repeat, not a mock-up, and its page says what it does not show.

| Demonstration | What it shows |
| --- | --- |
| [One database through four modules](https://amarnath-parthiban.github.io/DataFoundry/#walkthrough) | Chinook with its keys removed: inferred, copied, queried, broken on purpose and diagnosed. ContractBreaker is not in this run, because nothing connects it to a database |
| [Pagila without its keys](https://amarnath-parthiban.github.io/DataFoundry/modules/schema-archaeologist.html#example) | The inferred graph, with the Evidence and closest rival of each line |
| [A synthetic Pagila](https://amarnath-parthiban.github.io/DataFoundry/modules/data-mirage.html#example) | Real and synthetic distributions side by side |
| [Late orders by country](https://amarnath-parthiban.github.io/DataFoundry/modules/intent-compiler.html#example) | Each typed Step beside the SQL it became |
| [A title that is too long](https://amarnath-parthiban.github.io/DataFoundry/modules/contract-breaker.html#example) | The bytes sent, the answer and three replays |
| [Every job said it succeeded](https://amarnath-parthiban.github.io/DataFoundry/modules/pipeline-autopsy.html#example) | A late input, found upstream of the join that shows the damage |

## Technology

Python 3.13 in a [uv](https://docs.astral.sh/uv/) workspace. Pydantic, SQLAlchemy and Alembic over PostgreSQL 18 for app state, or a SQLite file for Schema Archaeologist, and DuckDB for analytics. Typer for the command line. FastAPI and a React and TypeScript page for local review. sqlglot compiles Intents, Schemathesis tests APIs, and OpenLineage describes pipeline runs. Ollama runs the optional local model.

The public website is static: [`apps/site`](apps/site/) generates it from the report files, with no framework, no web font and no request to another host.

## Installation

You need Git and [uv](https://docs.astral.sh/uv/), which installs Python 3.13 if you do not have it.

```sh
git clone https://github.com/amarnath-parthiban/DataFoundry.git
cd DataFoundry
uv sync
uv run datafoundry --version
```

That is enough for the demos and for Schema Archaeologist, which keeps its history in [a file on your machine](docs/USAGE.md#the-local-app-state). The other four modules' commands keep theirs in PostgreSQL, and the repository has a Docker Compose file for it. Once its address is set, Schema Archaeologist uses it too, and starts empty there:

1. Copy `.env.example` to `.env` and choose both passwords.
2. Run `docker compose up -d`. On Windows, run it inside WSL2 and keep a WSL terminal open: WSL stops the VM, and PostgreSQL with it, when no session is left.
3. Create the app database's tables:

   ```sh
   export DATAFOUNDRY_DATABASE_URL=postgresql+psycopg://datafoundry:<password>@127.0.0.1:5432/datafoundry
   uv run alembic upgrade head
   ```

   In PowerShell, set the address with `$env:DATAFOUNDRY_DATABASE_URL = "..."`. Use `127.0.0.1` rather than `localhost`: on Windows, `localhost` tries IPv6 first and stalls.

For the optional model, install [Ollama](https://ollama.com/) and run `ollama pull qwen3:8b`. It is pinned by its digest, so a changed model is refused. [Troubleshooting](https://amarnath-parthiban.github.io/DataFoundry/start.html#trouble) covers the common problems.

## Quick start

One command, with no database server, model, Node.js or download beyond `uv sync`:

```sh
uv run datafoundry demo          # opens http://127.0.0.1:8000/ on Chinook, a small sample database
```

It analyzes Chinook with its declared keys removed and opens the page. Open the review, accept a Relationship under its Evidence, then see it in the exported schema. Everything stays in memory, and Ctrl+C ends it.

The scripts below also run in memory, with no database server, Docker or model. Each writes HTML reports into the folder you name, and refuses one that exists. All but the ContractBreaker demo download Chinook, a small sample database, once.

```sh
uv run python scripts/demo_platform.py ../demo-platform          # four modules on one database
uv run python scripts/demo_contractbreaker.py ../demo-contract   # an API defect, found and replayed
uv run python scripts/demo_mirage.py ../demo-mirage chinook      # infer, copy, infer again
uv run python scripts/demo_autopsy.py ../demo-autopsy            # a late input, found and explained
```

Open `../demo-platform/investigation/investigation.html` first: it names the Step that failed, and why.

Then analyze a database of your own. This needs no server either, and your Verdicts are still there the next day:

```sh
uv run datafoundry source add shop sqlite:///path/to/shop.db
uv run datafoundry snapshot take shop
uv run datafoundry analyze shop          # prints the run's ID
uv run datafoundry report <run-id>       # run.json and run.html
uv run datafoundry document <run-id>     # document.html, to send to a colleague
```

## Using each module

[docs/USAGE.md](docs/USAGE.md) has every command, what it writes and what it refuses.

| Module | Start with |
| --- | --- |
| [Schema Archaeologist](docs/USAGE.md#schema-archaeologist) | `datafoundry source add`, `snapshot take`, `analyze`, `report`, `verdict accept`, `export` |
| [Data Mirage](docs/USAGE.md#data-mirage) | `datafoundry generate <run-id>`, `dataset report`, `dataset diff` |
| [Intent Compiler](docs/USAGE.md#intent-compiler) | `datafoundry intent compile`, `intent approve`, `intent run`, `intent report` |
| [ContractBreaker](docs/USAGE.md#contractbreaker) | `datafoundry contract run`, `contract replay`, `contract report` |
| [Pipeline Autopsy](docs/USAGE.md#pipeline-autopsy) | `datafoundry autopsy ingest`, `autopsy investigate`, `autopsy report` |
| [Review page and API](docs/USAGE.md#the-web-page-and-api) | `datafoundry serve`, or `datafoundry demo` to try it |

## How it is evaluated

Each module has a versioned set of cases with known answers and a versioned pass bar. Development cases are for tuning. A holdout is sealed until a release and opened once, and one that has shaped the work is retired. The two are never pooled. A release can miss its bar, and then its notes say so.

- [Evaluation strategy](docs/EVALUATION_STRATEGY.md): the datasets, metrics, bars and every past result, failed experiments included.
- [Architecture](docs/ARCHITECTURE.md): layers, contracts, storage and events.
- [Threat model](docs/THREAT_MODEL.md): what DataFoundry defends against, and what it does not.
- [Glossary](GLOSSARY.md): the terms with capital letters.

## Limitations

- **It is a single-user, local tool.** There is no login, and anyone with your account on the machine can read its files. Do not run it on a computer you share.
- **The benchmarks are small and public.** Every database scored is a teaching or demonstration one. None is a production schema.
- **Schema Archaeologist misses Relationships** whose names give no hint, and chains where one Key is handed down several tables.
- **Data Mirage does not guarantee privacy.** It copies rare combinations more often than chance allows on some databases.
- **Intent Compiler understands less than a free-form model.** On the unseen questions of 0.2.0 the same model writing plain SQL got more right, so the proposal step is its weakest part. Intents you write yourself do not depend on it.
- **ContractBreaker 0.1.0 finds what its engine finds** on the sealed defects. Its replay and reports are the addition so far.
- **Pipeline Autopsy has been scored mostly on simulated failures.** On failures injected into a real Airflow it could judge 4 of 12 and ranked the cause first in 3. It cannot see wrong values with normal counts or a cause outside the lineage, and most event producers send too few statistics for all its detectors.

## Status and roadmap

All five modules are released. [docs/STATUS.md](docs/STATUS.md) lists each one's features and releases.

- **On `main`, not released:** a sixth benchmark database for Schema Archaeologist, and replay with earlier requests for ContractBreaker, whose development runs are on the scorecard, marked as unreleased. Also `datafoundry demo`, Schema Archaeologist without a database server, a form that builds an Intent, a Schema Archaeologist check step for a pipeline, and an Intent's result written to a new DuckDB or SQLite file.
- **Tried and not released:** a third prompt for Intent Compiler. It met every development bar and missed both on a new sealed set of 60 questions, so the second prompt stays. [Its result](https://amarnath-parthiban.github.io/DataFoundry/scorecard.html#ic-prompt-version-3) is on the scorecard too.
- **Measured and dropped:** name embeddings, recalibration from Verdicts, SDV as the default and more, with their numbers, in [`reports/did-not-work.html`](reports/did-not-work.html).
- **Open research:** see the [open issues](https://github.com/amarnath-parthiban/DataFoundry/issues), where an idea that needs a decision first is labelled `needs-decision`.

## Development

```sh
uv run python scripts/verify.py    # every check, then the command line end to end on a scratch database
uv run datafoundry-site            # rebuild the website and this file's results after a report changes
```

The single commands are in [CLAUDE.md](CLAUDE.md#commands), and [docs/VERIFICATION.md](docs/VERIFICATION.md) says what each proves. To contribute, open an issue first for anything that changes behavior. Work on a branch, meet the [definition of done](docs/DEFINITION_OF_DONE.md) and open a pull request. An architectural change needs a decision record. Releases follow [docs/RELEASE.md](docs/RELEASE.md).

## License

[MIT](LICENSE). The optional `sdv` extra installs SDV, which is under the Business Source License 1.1.
