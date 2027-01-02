# Status

What each module does today, with the tickets, migrations and releases behind it. All five modules are released. Their results are on the [scorecard](https://amarnath-parthiban.github.io/DataFoundry/scorecard.html), every command is in [USAGE.md](USAGE.md), and the [README](../README.md#status-and-roadmap) lists what is planned.

## Schema Archaeologist

- Schema Archaeologist's `analyze` infers, scores, selects and reconciles Keys and Relationships, derives Findings and labels each table's role by rules (ticket 016; check on claim kinds in migration `0005`), scored by a model trained on six benchmarks.
- A source can be marked production (`source add --production`, `source mark`, migration `0015`), and then no module opens it (ticket 413, issue #185).
- `eval` runs leave-one-database-out on Chinook, TPC-H, Northwind, Pagila, AdventureWorks and employees (PostgreSQL), with dirty variants and a feature ablation, and writes `evaluation.html`, which also gives the recall among selected and undecided claims together.
- Each run counts the checks that were done, left out by a search cap or failed (by error class), and `analyze` and the report show one line of them.
- `report` writes `run.json` and an offline `run.html`.
- `document` writes one offline page to send to a colleague: each table's likely purpose, Keys, joins, open questions and columns, in plain words, with names and counts only ([ticket 517](../.wayfinder/517-df2-discovery-map-prototype.md)).
- `run diff` writes `diff.json` and `diff.html` comparing two runs' claims by subject (`GET /api/runs/{old}/diff/{new}` returns the same JSON, issue #211).
- `verdict` records accept or reject (migration `0002`), and a rejected claim is not selected again in later runs of its source (ticket 017); a run also keeps the Keys and Relationships it nearly selected as undecided claims, which the report shows apart from the selected ones and a person can accept or reject (ADR 0021, roadmap item S1.1).
- `analyze --no-values` runs the same analysis and stores no value read from the source: no minimum or maximum, and no error text (roadmap item S5.3, MD-10). `analyze` reads a PostgreSQL, MySQL or MariaDB source at one moment.
- `export` prints accepted claims as DDL, DBML or Mermaid and can try the DDL on an empty shadow database (`GET /api/runs/{id}/export` returns the text only, issue #212).
- `analyze --narrate` asks a local Ollama model, pinned by digest, to explain each selected Relationship and keeps an answer only if every number and name in it is in the Evidence (ticket 018).
- `narrate-eval` scores a model, locally only.
- The Ollama adapter and the shared checks are in `packages/ai` (ADR 0014).
- `scripts/latency.py` times TPC-H SF1.
- Releases 0.1.0 and 0.2.0 are tagged.

## Data Mirage

- Data Mirage's map (`.wayfinder/100`) is closed.
- `generate` writes a relational SQLite copy (or, with `--out-format`, a Parquet folder or a new PostgreSQL database; issue 58) from a Gaussian copula per table, with `--scale` multiplying row counts by each table's Role (issue 57), and a JSON record with the Fidelity of the copula and the independent-marginals baseline and the Privacy risk measured against a 20% holdout, and stores the record in `synthetic_dataset` (migration `0003`).
- `dataset report` rebuilds `dataset.json` and an offline `dataset.html` from it.
- The page draws the record's aggregate charts (binned shares, common labels, correlations; ADR 0008).
- `generate --series <name>` adds the copy to a user-named series as a DatasetVersion whose parent is the series' latest, and `dataset diff` prints two datasets' lineage, config, row counts and Fidelity and Privacy-risk deltas (ticket 110, migration `0006`).
- `dataset eval` runs the benchmarks through generation with three seeds against the ticket 106 pass bar (version 3, privacy measured against chance, small tables unjudged) and writes `mirage_evaluation.json`.
- `scripts/demo_mirage.py` is ticket 107's round-trip demo.
- `scripts/mirage_latency.py` generates TPC-H at a larger scale factor and records each phase's time and the peak memory (issue 65). `generate --no-baseline` leaves the baseline out: the same copy, 43% less time at SF0.1 (S3.6).
- Pagila keeps all 18 Relationships; the one it gained is gone since issue 53 generates source-unique columns as unique (measured on a SQLite copy of the dump).
- Rows are made through a `Generator` port (ticket 105); SDV plugs in there as an optional extra (`uv sync --extra sdv`, `--generator sdv`, ADR 0011), never a core dependency.
- An experimental `dp` generator (`--generator dp --epsilon <e>`, ticket 109, ADR 0013) adds differentially private noise to the modelled columns' value shares and rank correlations only.
- `scripts/dp_experiment.py` writes its fidelity-versus-epsilon curves to `reports/mirage/dp-experiment/`.
- Data Mirage 0.1.0's release reports are in `reports/mirage/v0.1.0/` (`scripts/mirage_reports.py`); it misses the rare-copy bar on AdventureWorks and on Northwind's seed 1.
- Since then, a child's rows are placed under parents whose dates come before theirs (roadmap item S3.4, ADR 0022): TPC-H's impossible date orders fall from about 48% to at most 1.0% of rows, and no bar is newly missed.

## Intent Compiler

- Intent Compiler's planning map (`.wayfinder/400`, from issue #80) is closed: the MVP is decided (about 60 hours; a typed IR of 13 operations written as YAML or produced by `qwen3:8b` from a Request; validation, approval and a sqlglot-to-DuckDB compiler that never runs model-written SQL, per ADR 0018; migration `0010`; a Northwind demo; CLI only).
- Built so far: `modules/intent_compiler` holds the IR (ticket 404) and its written form, YAML read with aliases, duplicate keys and files over 64 KB refused and expression strings parsed by sqlglot into the whitelisted tree (ticket 405), and ticket 406's five validation passes over a Catalog port (well-formed, source and permission, types, semantic errors and warnings, approval needed), each refusal named by a stable rule code; ticket 407's optimizer (three drop rules, and since issue #186 a filter moved before a join) and sqlglot compiler, fixed by golden SQL tests, which turn a checked Intent into a hashed Plan; and its runner, which runs a Plan on in-memory DuckDB with the source attached read-only, one thread, no spilling, a memory limit, timeout and row limit, and publishes exports and reports only once every Step succeeded; the use cases that compile (storing every attempt, refused or not), approve (an Approval tied to the Plan's hash) and run (refusing without a matching Approval or with an export folder that exists, failing with `source_changed` when a read table changed), over a store in PostgreSQL (migration `0010`, six append-only tables) or in memory and Sources read through Schema Archaeologist's `api`.
- YAML is read with YAML 1.2's booleans only, so `on:` and `no` stay words.
- `datafoundry intent compile|plan|approve|run|report` drive them from the CLI, with offline `plan.html`, `plan_run.html` (no rows) and the PlanRun's OpenLineage events for `autopsy ingest` (issue #187) and a `report` Step's page through the shared report kit.
- `scripts/demo_intent.py` is ticket 410's worked example on Northwind.
- Ticket 409's case files (`evaluation/cases.json`, 40 development cases, version 1, and `holdout.json`, 15, version 2 since 0.2.0, written by a fresh subagent and sealed by its SHA-256 in ticket 409; version 1 is in tag `ic-v0.1.0`) hold a reference Intent per `compile` case, and `intent eval --reference` runs the ceiling, every reference compiled and run twice with no model, in CI's benchmark job.
- `intent compile --request` asks `qwen3:8b` (prompt version 2) for the written form as JSON held to a schema narrowed to the source, or a refusal, and compiles it as a written Intent; each call is a stored ModelInvocation, and its Plan always needs an Approval (ticket 405).
- `intent eval` without `--reference` scores the front end against ticket 409's pass bar, locally with Ollama, beside a text-to-SQL baseline whose SQL is parsed and, on compile cases, run under ADR 0019's guards (evaluation version 2, ticket 411); `qwen3:8b` with prompt version 1 misses it on development and the holdout (outcome 0.68 and 0.67, execution match 0.54 and 0.45, no unauthorized runs); prompt version 2, written from the development misses, meets the development bars (outcome 0.90, execution match 0.86) and misses them on holdout version 2 (0.67 and 0.45, where the text-to-SQL baseline matched 10 of 11).
- `scripts/intent_reports.py` writes the release reports (development, the holdout run once, the worked example): Intent Compiler 0.1.0 (`reports/intent/v0.1.0/`, prompt version 1) is tagged `ic-v0.1.0`, and 0.2.0 (`reports/intent/v0.2.0/`, prompt version 2) `ic-v0.2.0`; both miss the pass bar on the holdout.
- An `export` Step can write a new DuckDB or SQLite file with one table, always behind an Approval, and never at a model's request (issue #184, ticket 414).
- Intent Compiler warns, with the code `join_not_in_graph`, about a join that follows no Relationship of the source's latest SchemaGraph that may be used (roadmap item S3.1).
- Listing those Relationships in the prompt was tried on development and not kept: outcome accuracy fell from 35 of 40 to 32 of 40 in each of three runs.
- Letting the model answer in SQL that is lifted into an Intent was tried inside the evaluation (roadmap item S3.2): with refusal rules and a field for the file or page asked for, execution match rose from 22 to 27 of 28 on development and outcome accuracy from 35 to 39 of 40.
- The maintainer accepted it as an amendment to ADR 0018, and prompt version 3 asked for SQL: it met every development bar (38 of 40 and 27 of 28, no wrong Plan).
- Where no Key is known, a grouped id was proved unique by a `check` Step when the Plan ran.
- It missed both bars on the new sealed set (S3.3: outcome accuracy 0.68 and execution match 0.55 on 60 Requests over Northwind and Chinook), so it was not released, the amendment is recorded as rejected, and version 2 is the front end on `main` again.
- Intent Compiler has a new sealed holdout, version 3 of its cases, 60 over Northwind and Chinook, written by a separate session and opened once, on 2026-12-24 (roadmap item S3.3, ticket 409).

## ContractBreaker

- ContractBreaker's planning map (`.wayfinder/300`) is closed: the MVP is decided (API contracts only, the pinned Schemathesis CLI behind an adapter per ADR 0017, migration `0007`, no LLM).
- Built so far: `contract run` runs Schemathesis 4.35.0 in a subprocess against the shipped sample service (`modules/contract_breaker`, defects behind switches) or a loopback URL behind `--allow-local` (safe methods and ticket 310's budgets), and stores the Contract, the ContractRun and one Violation per failing check and operation, credentials and response bodies removed (migration `0007`, its four tables append-only), each replayed three times right after the run through Schemathesis's crash file and `st replay` (stored since migration `0008`).
- `contract replay <violation-id>` sends it again.
- `contract report <run-id>` writes `contract_run.json` and an offline, scriptless `contract_run.html` with the shared report kit, plus the run's regression test and CI report (Schemathesis's pytest file and junit report, kept since migration `0009`, credential blanked, response bodies kept).
- `contract verdict <violation-id> accept|reject` records a person's Verdict, the latest of which the report shows.
- `scripts/demo_contractbreaker.py` is ticket 309's worked example (the clean sample, then one defect found, replayed and reported); ticket 308's defect manifest (`evaluation/defects.json`, version 1: 18 development defects, 6 holdout, 3 known misses) is built as switches of the sample service; ContractBreaker's own checks (class 6: a GET changes nothing, a repeated PUT or DELETE has the same effect, the sample's declared invariant) run as Schemathesis custom checks loaded through `SCHEMATHESIS_HOOKS` (ADR 0017).
- `contract eval [--holdout]` runs ticket 308's benchmark (each defect alone in a fresh sample, 3 seeds, ContractBreaker and plain Schemathesis as the baseline, the clean service as control, cases in parallel) and writes `contract_evaluation.json` and an offline page against pass bar version 1.
- `scripts/contract_reports.py` writes ContractBreaker 0.1.0's release reports to `reports/contract/v0.1.0/` (development, the holdout run once, the worked example), and ADR 0017 is accepted; ContractBreaker 0.1.0 is tagged `cb-v0.1.0` and misses its pass bar.
- Since then a run keeps every request in order (migration `0012`), and a sample run's Violation that does not reproduce alone is replayed on a fresh sample after the earlier requests (`0013`) and then with the fewest of them that are enough (`0014`).
- `contract eval` counts a Violation that reproduces with its history, and shows the rate without them beside it (MD-05).
- ContractBreaker has a new sealed holdout, version 2 of its defect catalogue, written by a separate session and not opened (roadmap item S2.5, ticket 308).

## Pipeline Autopsy

- Pipeline Autopsy's map (`.wayfinder/200`) is closed; ADR 0009 records its shape.
- `autopsy simulate` runs the simulated Chinook pipeline (or, with `--source`, on any SQLite file with its tables, such as a Data Mirage copy; ticket 219) with one of 21 Failure scenarios and writes OpenLineage JSONL with `truth.json`.
- `autopsy ingest` stores one WorkflowRun and its ExecutionEvents (migration `0004`, all five of its tables), from the simulator or any OpenLineage producer such as Airflow, whose many-run file `autopsy split` divides (ticket 212).
- `autopsy investigate` ranks its lineage nodes as Suspects against the earlier healthy runs (tickets 210 and 211, algorithm version 2) and stores the Investigation, naming the failure classes whose detector had no input. It compares the last 30 healthy runs, leaves out a run with an accepted Suspect, and stores that choice (S4.2, ticket 217 as amended).
- On events recorded from a real Airflow 3.4.1 with 12 faults put in by hand, 4 faults could be judged and 3 ranked first; the row-count, schema, reference and null detectors had no input (S4.1, `scripts/recorded_autopsy.py`, `reports/autopsy/recorded-airflow-3.4.1/recorded.json`).
- `autopsy investigations` lists the stored Investigations, newest first, as `GET /api/investigations` does (issue #210).
- A Workflow is a namespace and the name of its parent job, so the DAGs of one Airflow are told apart (ticket 204, as amended).
- `autopsy incidents` groups a Workflow's investigated failures whose top Suspect has the same node and class, each within 3 consecutive runs of the one before, computed on demand and never stored (ticket 215).
- `autopsy eval` scores it on 126 simulated cases, 3 of whose scenarios show a symptom before their cause (ticket 211), and healthy controls against ticket 206's pass bar and writes `autopsy_evaluation.json` and an offline page. `--workflow chinook_marts` scores a second pipeline apart, on 189 cases: it misses the AC@3 bar, at 0.86.
- `autopsy simulate|eval --check-step` (issue #83, ticket 218), off by default, has Schema Archaeologist analyse each join's tables and puts its broken-reference Findings on the Job's event as a versioned facet (ADR 0024). The Evidence in `investigation.json` then names the claim. On the 126 development cases no result changes, no page shows a claim, and the evaluation takes about 2.4 times as long ([results](EVALUATION_STRATEGY.md#the-check-step-issue-83)).
- `autopsy report` writes `investigation.json` and an offline `investigation.html` with the lineage graph.
- `autopsy recovery-plan` stores a RecoveryPlan for an Investigation's top Suspect (migration `0016`; ticket 214, option A): the Jobs to fix and rerun, in dependency order, from fixed rules and no model. It is advice that nobody has checked, the report shows it as such, and nothing runs it or verifies it.
- `scripts/demo_autopsy.py` is ticket 209's worked example.
- `autopsy narrate` asks a local Ollama model, pinned by digest, to explain the top 3 Suspects and keeps its answer only if it passes the checks against the Evidence (ticket 208, `docs/AI_ENGINEERING.md`), `autopsy verdict` records a person's accept or reject of one Suspect (migration `0011`; ticket 217), shown on that Investigation's page and as history on later ones of the same node and class, never changing a ranking.
- `autopsy narrate-eval` scores a model on the 126 cases or, with `--holdout`, on ticket 213's held-out cases, locally only.
- `scripts/autopsy_reports.py` writes a Pipeline Autopsy release's reports. 0.2.0's, tagged `pa-v0.2.0`, are in `reports/autopsy/v0.2.0/`: each simulated pipeline's development set and its holdout, run once, the recorded Airflow runs and the worked example. `chinook_daily` meets pass bar version 1 on both sets. `chinook_marts` misses it on both: AC@3 0.86 on development, and a false-positive rate of 0.16 on the holdout. 0.1.0's, tagged `pa-v0.1.0`, are in `reports/autopsy/v0.1.0/`.

## Local API and review page

- `serve` runs the local HTTP API (`apps/api`, FastAPI) on 127.0.0.1 only: read-only lists and reports (Intent Compiler's Plans and PlanRuns too, issue #189, and ContractBreaker's ContractRuns with their Violations and replay commands, roadmap item S1.5) plus Verdict posts with a CSRF token (ticket 019, ADR 0015); `apps/web` is a Vite, React and TypeScript review page over it, styled by the report kit (Verdicts on a run's claims, each under its Evidence and the least certain first, undecided claims included, roadmap item S1.2; then lists of the stored records), which `serve` serves once built, behind a CSP and with the CSRF token written into it (issue #213).
- The Plans tab builds an Intent's text from choices (one table, joins from the schema graph, filters, measures and groups), with no model; `intent compile --file` stays the only validator (roadmap item S5.4).
- `status` shows what is configured and the latest executions of every module, and `storage list` and `storage clear` show and clear the local folders (roadmap item S5.3).
- Without `DATAFOUNDRY_DATABASE_URL`, `serve`, `status` and Schema Archaeologist's commands work from a local SQLite file; the other modules still need PostgreSQL ([ADR 0026](adr/0026-local-app-state-in-a-sqlite-file.md)).
- `demo` analyzes a bundled Chinook without its declared keys and serves the page over in-memory state, with no app database, model or Node.js; the page opens on an Overview of the sources and the latest executions, and Review shows the accepted claims as exported text (roadmap item S5.1, ADR 0025).

## Public website

- `apps/site` generates the website that GitHub Pages serves, `reports/scorecard.json` and the README's results from `reports/catalog.json` and the release reports (ADR 0023). The scorecard page shows all five modules' releases with each check's interval and decision, and says which results come from injected faults (roadmap item S5.2). `datafoundry-site --check` and a test fail when a generated file is out of date.
- `scripts/demo_platform.py` runs Schema Archaeologist, Data Mirage, Intent Compiler and Pipeline Autopsy on one database. Its recorded run is in `reports/platform/2026-12-24/`, and the website's front page is drawn from it.

## Where decisions live

- Decisions live in `.wayfinder/` (closed planning maps `000`, `100`, `200`, `300` and `400`; open map `500`, DataFoundry 2.0; each ticket's Resolution is authoritative) and `docs/adr/`.
- Future work is tracked as GitHub issues (#36 onward; labels `module:*`, `area:*`, `needs-decision`, `P1`-`P3`); an issue labelled `needs-decision` gets a wayfinder ticket or ADR before it is built.
- Read the relevant ticket before designing or building anything.
- `docs/background/` holds the original blueprint and module brief: historical, superseded where the map decided otherwise.
