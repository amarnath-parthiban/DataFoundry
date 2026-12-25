# Architecture

DataFoundry is one modular monolith. It has five modules, Schema Archaeologist, Data Mirage, Pipeline Autopsy, ContractBreaker and Intent Compiler, three shared packages, and two apps, the `datafoundry` CLI and the local HTTP API it serves, plus a web page over that API. This page says how the code is laid out, how a run flows through it, and where state lives. The decisions behind it are in [`.wayfinder/`](../.wayfinder/000-map.md) and [`docs/adr/`](adr/).

## Layout

```
apps/cli/                          datafoundry_cli: the composition root (Typer)
apps/api/                          datafoundry_api: the HTTP API (FastAPI) and the list rows the CLI prints
apps/web/                          a Vite, React and TypeScript page over the HTTP API, styled by the report kit
apps/site/                         datafoundry_site: writes the public website and scorecard from reports/ (ADR 0023)
modules/schema_archaeologist/
  src/schema_archaeologist/
    api.py                         the only import the CLI may use
    domain/                        pure logic: candidates, features, scoring, selection, Findings, SchemaGraph, diff, export
    application/                   use cases (analysis, catalog, report, verdicts, graph, export), ports, events
    infrastructure/                SQLAlchemy reflection, DuckDB probe, repositories, report pages, shadow database
    evaluation/                    benchmarks and holdouts, PostgreSQL loading, dirty variants, training, harness
    scoring_models/                the shipped model, the fold models and the hand-set prior
modules/data_mirage/
  src/data_mirage/
    api.py                         generate, get_dataset, evaluate_benchmarks; imports Schema Archaeologist only through its api
    domain/                        blueprint, relational generation, integrity checks
    application/                   the generate use case, ports, events
    infrastructure/                catalog over schema_archaeologist.api, DuckDB value reader, SQLite, Parquet and PostgreSQL writers, repositories, report
    evaluation/                    the benchmark harness and its pass bar (ticket 106)
modules/pipeline_autopsy/
  src/pipeline_autopsy/
    api.py                         simulate, ingest, investigate, report, evaluate; imports Schema Archaeologist only through its api
    ingestion/                     OpenLineage RunEvent models, the EventSource port and its JSONL adapter
    reconstruction/                a WorkflowRun's job runs and LineageEdges, rebuilt from its events
    anomaly_detection/             one detector per failure class against the healthy runs (ticket 210)
    root_cause/                    Suspects ranked over the lineage, with Evidence (tickets 205, 210)
    application/                   the ingest and investigate use cases, the report model, ports and events
    infrastructure/                PostgreSQL and in-memory repositories, the investigation page
    evaluation/                    the simulated Chinook pipeline, its Failure scenarios, the harness and pass bar (ticket 206)
modules/contract_breaker/
  src/contract_breaker/
    api.py                         run, list, replay, report, verdict, evaluate; imports no other module
    domain/                        the loopback rule for targets, Violations and the credential filter
    application/                   the run, replay, report and verdict use cases, ports and events
    infrastructure/                the Schemathesis adapter, the own checks, spec reader, repositories, report
    evaluation/                    the sample service, its defect catalogue, the benchmark and pass bar (ticket 308)
modules/intent_compiler/
  src/intent_compiler/
    api.py                         compile, approve, run, report, evaluate; imports Schema Archaeologist only through its api
    ir/                            the typed IR: an Intent of Steps, and the refusals every stage reports (ticket 404)
    parser/                        the written form: YAML, and expressions parsed into trees (ticket 405)
    validation/                    the passes over an Intent, against a Catalog (ticket 406)
    compiler/                      the optimizer pass and the sqlglot compiler that builds a Plan (ticket 407)
    runtime/                       runs a Plan on in-memory DuckDB, the source attached read-only (ticket 407)
    application/                   the use cases, the front end for a Request, the report model, ports and events
    infrastructure/                PostgreSQL and in-memory stores, sources, the Ollama model, reports
    evaluation/                    the case files, the reference ceiling, the front end's scores (ticket 409)
    examples/                      an Intent in its written form
packages/ai/                       ask a local Ollama model pinned by digest, and check its answer's numbers (ADR 0014)
packages/report_kit/               the look and navigation every report page shares (ADR 0012)
packages/source_access/            attach a source to DuckDB read-only (ADR 0006)
migrations/                        Alembic revisions for the app database (0001-0015)
scripts/verify.py                  end-to-end verification (docs/VERIFICATION.md)
```

Code moves into `packages/` only when a second module needs the code itself. `source_access` is the first: Schema Archaeologist, Data Mirage and Intent Compiler attach sources through it. `report_kit` is the second: every module's report pages draw their tokens, top bar and footer from it. `ai` is the third: Pipeline Autopsy and Schema Archaeologist both narrate through its Ollama adapter and its checks, and Intent Compiler's front end asks its model through the same adapter.

## Layers

`pyproject.toml` holds import-linter contracts, and CI fails when one breaks:

1. **Layers, top to bottom:** `evaluation`, `infrastructure`, `application`, `domain`. A layer imports only layers below it. Data Mirage has the same layers. Pipeline Autopsy's are `evaluation`, `infrastructure`, `application`, `root_cause`, `anomaly_detection`, `reconstruction`, `ingestion`; the last five import no framework and no other module. ContractBreaker has the same four layers as Schema Archaeologist. Intent Compiler's are `evaluation`, `infrastructure`, `application`, `runtime`, `compiler`, `validation`, `parser`, `ir`.
2. **Framework-free core:** `domain` and `application` import none of SQLAlchemy, DuckDB, Typer, FastAPI, scikit-learn or Jinja2. Data Mirage's core also imports neither Schema Archaeologist nor `source_access`; numpy and scipy are allowed. ContractBreaker's core imports neither Schemathesis, Hypothesis, requests nor uvicorn ([ADR 0017](adr/0017-contractbreaker-runs-the-schemathesis-cli.md)). Intent Compiler's `ir`, `parser`, `validation`, `compiler` and `application` import neither DuckDB, SQLAlchemy, Jinja2, Schema Archaeologist nor `source_access`; only `runtime` touches DuckDB.
3. **The apps use the APIs:** `datafoundry_cli` and `datafoundry_api` import only the modules' `api`: `schema_archaeologist.api`, `data_mirage.api`, `pipeline_autopsy.api` `contract_breaker.api` and `intent_compiler.api`.
4. **Modules meet at `api`:** Data Mirage and Pipeline Autopsy import only `schema_archaeologist.api`. Neither earlier module imports a later one, and Pipeline Autopsy never imports Data Mirage or an OpenLineage client ([ticket 207](../.wayfinder/207-pa-reuse-modules.md)). ContractBreaker imports no other module, and none imports it ([ticket 306](../.wayfinder/306-cb-reuse-modules.md)). Intent Compiler imports only `schema_archaeologist.api`, for the registry, snapshots, accepted Keys and Findings, and none imports it ([ticket 408](../.wayfinder/408-ic-reuse-modules.md)).
5. **Packages stay below modules:** `ai`, `source_access` and `report_kit` import no module and no app.

ContractBreaker's engine port, `ContractEngine`, takes the OpenAPI text, a base URL and `RunSettings` and returns plain Violations. Its adapter, `infrastructure.schemathesis_cli`, writes the text into a temporary folder, runs the pinned `st run` there in a subprocess, and parses its `json` and `ndjson` reports. The use case `run_contract` refuses any target that does not resolve to loopback and pins the URL to the resolved address before the engine sees it. It reads the spec itself (`SpecReader`), so the Contract stored is the text tested, identified by its SHA-256, and stores the ContractRun and its Violations through `ContractRunRepository` (migration 0007, [ticket 309](../.wayfinder/309-cb-interface-persistence.md)). A Violation's ID is a UUIDv5 of its run's ID and its check, method and path, which are unique in the run. The port's `replay` sends one Violation's reproduction again through `st replay` and answers reproduced, not reproduced or inconclusive. `run_contract` replays each Violation three times right after the run, against the same service, and stores how many reproduced (`replays_failed`); `contract replay` (`application.replay`) does the same later, against a fresh sample service or the run's own service (ADR 0017, spike on replay). On the sample, both replay a Violation that does not reproduce every time three times more, each on a fresh sample that first gets what the run had sent before the reproduction, from the journal (`replays_failed_with_history`, migration 0013, roadmap item S2.2). When that works every time, the run then searches for the fewest earlier requests that are enough (`shortest_history`, migration 0014, S2.3), which the CLI counts and the report and the page list. `contract report` (`application.report`, `infrastructure.report`) writes the stored run as `contract_run.json`, each Violation with its ID, and a scriptless `contract_run.html` drawn with the shared report kit (ADR 0012); the replay file stays in the store. The adapter also keeps Schemathesis's junit report and pytest file, the credential blanked (`kept_reports`), in `contract_run_report` (migration 0009); `contract report` writes them as `junit.xml` and `test_contract_run.py`, ticket 303's CI report and regression test. The run's journal, every request in order, is in `contract_run_request` (migration 0012, roadmap item S2.1): Schemathesis's own requests from the `ndjson` report, and the extra ones the own checks send, which that report leaves out and `own_checks` logs. Each Violation has its request's position in it. `contract verdict` (`application.verdict`) records a person's ContractVerdict on a Violation, accept for a defect of the service or reject for a fault of the Contract or the check, in `contract_verdict`; the report shows each Violation's latest one. The sample service (`evaluation.sample_service`) carries ticket 308's defect catalogue, `evaluation/defects.json` (version 1, read by `evaluation.manifest`), as switches that are off by default; a test checks that each switch changes what its scenario observes. Ticket 303's class 6, ContractBreaker's own checks, are Schemathesis custom checks in `infrastructure.own_checks`, which the adapter loads into `st run` and `st replay` through `SCHEMATHESIS_HOOKS`; `RunSettings.invariant` declares the invariant one of them checks after each DELETE (ADR 0017). `contract eval` (`evaluation.benchmark`) runs ticket 308's cases, one process each with its own sample service, and scores them: a defect is found in a case only if a result names its operation and check and reproduced on all three replays; the baseline is the same adapter with `RunSettings.own_checks` off.

Intent Compiler reads an Intent from its written form (`parser`, YAML or the same document as JSON) into the IR (`ir`, 13 operations, expressions as whitelisted trees). `validation` runs five passes over a `Catalog` port, each refusal named by a rule code. `compiler` drops redundant Steps and builds each Step's SQL from sqlglot objects into a hashed Plan. `runtime` runs a Plan on in-memory DuckDB with the source attached read-only through `source_access`, and publishes exports and reports only once every Step succeeded. The use cases (`application`) store every compile attempt, tie an Approval to the Plan's hash and refuse to run without a matching one, and store the PlanRun and its events once it ends, through `IntentStore` (migration 0010, append-only). `infrastructure.sources` fills the `Catalog`, with the Relationships of the latest SchemaGraph that may be used, and the source connection through `schema_archaeologist.api`; `application.request` is the front end: it asks a `RequestModel` port (`infrastructure.model`, Ollama through `packages/ai`) for the written form or a refusal, checks the answer and hands an Intent to the same compile use case. `infrastructure.report` writes `plan.html`, `plan_run.html` and a `report` Step's page with the shared report kit ([tickets 404 to 410](../.wayfinder/400-intent-compiler-map.md), ADR 0018).

`datafoundry serve` passes the app state it builds from `DATAFOUNDRY_DATABASE_URL` to `datafoundry_api.server.create_app`, which reads no configuration, and serves it on 127.0.0.1 ([ticket 019](../.wayfinder/019-local-http-api.md), [ADR 0015](adr/0015-local-http-api-without-authentication.md)). The API's endpoints call the same use-case functions as the CLI's commands: lists (Investigations too, issue #210), the run, dataset, investigation, Plan and PlanRun reports (the last two issue #189), a ContractRun's Violations with the command that replays each (roadmap item S1.5), run diffs (issue #211), exports as text (issue #212), and Verdicts.

The application layer talks to the outside through ports (`application/ports.py`): `SchemaReader`, `DataProbe` and `ProbeSession`, plus the repositories. Infrastructure implements them. `api.connect()` wires the PostgreSQL adapters, and `api.in_memory()` wires in-memory ones for evaluation and tests. Both load the shipped scoring model.

Data Mirage's ports follow the same pattern: `Catalog`, `ValueReader` and `ValueSession`, `DatasetWriter`, and `DatasetRepository`. A fifth port, `Generator`, makes the synthetic rows ([ticket 105](../.wayfinder/105-dm-sdv.md)). `api.generate` wires the built-in one, the domain's `generate`, or, with `--generator sdv` and the optional `sdv` extra, `infrastructure.sdv_generator` ([ADR 0011](adr/0011-sdv-as-an-optional-generator.md)), or, with `--generator dp --epsilon <e>`, the experimental `domain.dp` ([ADR 0013](adr/0013-dp-generator-stays-an-experiment.md)), whose noise comes from the operating system's random source rather than the seed. Its output is checked for integrity, measured and audited like the built-in output. The baseline it is compared with stays the built-in independent-marginals generator.

## A run, end to end

```
source add ──> snapshot take ──> analyze ──────────────────────────────> report ──> verdict
  DataSource     SchemaSnapshot    AnalysisRun                              run.json   Verdict
  (no password)  (reflection,      profile -> candidates -> prune ->        run.html   (append-only)
                  content hash)    probe containment -> score -> select ->
                                   reconcile -> derive Findings -> label roles -> persist
```

- **Reflection** reads the structure on a read-only connection: `SqlAlchemySchemaReader` for PostgreSQL and SQLite, `DuckDbSchemaReader` for MySQL and MariaDB (through `information_schema`), DuckDB files and Parquet or CSV folders (ADR 0010). PostgreSQL partitions and never-populated materialized views are not data assets. In a folder, each file is a table with DuckDB's inferred column types and no declarations.
- **Inference** runs blind to declarations. DuckDB profiles each column, attaching the source read-only. Key candidates come from uniqueness, and from a table's leading columns when those hold a Key (ADR 0005). Relationship candidates come from Keys. Candidates are pruned from the profiles, and containment is probed in DuckDB.
- **Scoring:** a scoring model (logistic regression coefficients in a JSON file) turns each candidate's features into a confidence. Every score keeps its per-feature contributions as Evidence.
- **Selection:** joint selection keeps the best-supported Keys and Relationships above the thresholds in `RunConfig`, and records each one's rivals and why they lost. Before it, a candidate whose latest Verdict in the DataSource is a reject is lowered just below its threshold, and `RunConfig.verdict_ids` records the Verdicts that did so ([ticket 017](../.wayfinder/017-sa-verdict-learning.md)).
- **Undecided claims** ([ADR 0021](adr/0021-undecided-claims-are-stored-beside-the-selected-ones.md)): a candidate that scored at least 0.2 but below its threshold, where nothing was selected for its columns, is stored as a claim with `tier` `undecided`, its Evidence and a plain reason. `RunRepository.claims` returns the selected claims unless the caller asks for the other tier, so only the report, which the web page draws, and SchemaGraph see these.
- **Reconciliation:** declared Keys and Relationships are checked against the data, and claims are marked as matching a declaration or not.
- **Findings:** orphaned values, violated declarations, tables with no Key, dead columns (always null, or one value in every row), and four more kinds that read the data once more (ticket 007's amendment): suspicious declared links, duplicated attributes, history gaps and overlaps, and denormalized column groups. Their Evidence holds counts only.
- **Roles:** rules label each table lookup, junction, fact, history or entity from the selected Keys and Relationships, row counts and column types ([ticket 016](../.wayfinder/016-sa-asset-roles.md)).
- **Narrate** (only with `analyze --narrate`, [ticket 018](../.wayfinder/018-sa-narration.md)): each selected Relationship's Evidence goes to a local Ollama model, pinned by digest, which answers with two sentences. An answer is kept only if every number and name it writes is in that Evidence; a rejected one keeps its failure class, not its text. The Narrations go into the run's metadata. With Ollama down the run completes without them. `narrate-eval` scores a model on the benchmarks' Relationships, locally only ([AI_ENGINEERING.md](AI_ENGINEERING.md)).
- **Persist:** the run and everything it found are inserted in one transaction at the end. A failed run is recorded with its error and no results.
- **Export:** `export <run-id>` prints the accepted Keys and Relationships (with `--min-confidence`, also every unrejected one at or above it) as DDL for the source's dialect, as DBML or as a Mermaid ER diagram. A Relationship with orphans is not exported; its Finding goes to stderr. An undecided claim is never exported, not even an accepted one. SQLite cannot add a constraint to a table, so its DDL rebuilds each table from the snapshot. `--validate <url>` restores the snapshot's tables, with no data, in an empty shadow database, applies the DDL and rolls everything back.
- **SchemaGraph** ([ADR 0020](adr/0020-schema-graph-contract.md)): `api.schema_graph` gives other modules one run's Keys and Relationships, declared, selected and undecided, each with the Verdict that counts now and the rule for whether it may be used. It is a versioned contract, computed at each read and never stored.

## Generating a SyntheticDataset

```
analyze ──> generate <run-id> ──────────> <id>.sqlite | Parquet folder | new database + <id>.json
            blueprint (declared + inferred - rejected) -> read source ->     synthetic_dataset row
            keys -> children per parent -> foreign keys -> copula -> integrity check
            + baseline (independent marginals) -> fidelity of both -> privacy risk -> charts
                                          dataset report <id> ──> dataset.json + dataset.html
```

- **Blueprint:** the run's tables, with the Keys and Relationships its SchemaGraph allows a consumer to use, read through `schema_archaeologist.api`. The log line and the event `generation.graph_read` count them by reason: declared, selected or accepted.
- **Reading:** DuckDB attaches the source read-only through `source_access` and reads each table's supported columns, sorted, so the output never depends on source row order. Values stay in memory; a repeated value is one shared object, and the baseline is generated and measured before the copula, so the two copies are never held together (issue 65). `generation.completed` and each evaluation seed record every phase's time (`phase_ms`).
- **Generation** ([ticket 101](../.wayfinder/101-dm-mvp-scope.md), [ADR 0007](adr/0007-own-generators-no-sdv.md)): row counts match the source, or with `--scale` follow each table's rule from its role: lookups keep theirs, entities and facts scale, junction and history tables scale with the tables they reference, `--keep` keeps a table, and a run without role claims scales every table; a table driven by a parent of the same scale takes the children its generated parents draw (issue #57). Key columns get fresh surrogates. Each table's driving Relationship hands out the source's children-per-parent counts over the generated parents; every other foreign key gets its own counts the same way, shuffled over the rows, and in a junction table's key each group's second parents are drawn weighted by the children they still have to get (issue #56). Where several Relationships leave the same columns, the nearest parent fills them, the one that references the others in turn; rows that repeat in another Key of foreign keys trade parents until it holds. Every other modelled column has its own empirical distribution, fitted on 80% of the rows, and a Gaussian copula per table draws the columns together, with the correlation of their normal scores. A number, date, time or boolean column whose fitted values all differ stays unique without a Key: each repeated draw is drawn again from its distribution (issue 53). A date column never before another of its table in any fitted row keeps its own draw, and in a row where that draw falls before one of those dates it becomes the latest of them plus a non-negative gap, read among the gaps of its start's weekday, or swaps draws with a row whose draw is that value or null and whose start allows its own, so the order holds in every row and the column keeps its drawn shares where a swap is found (issue 62). Last, where a parent's date is never after a child's in the fitted rows, the child's rows are dealt out again, whole, over their foreign keys, so that as many as possible follow that order ([ADR 0022](adr/0022-child-rows-are-dealt-to-parents-that-come-before-them.md)). Rare labels and high-cardinality text are never copied: such text gets built-in values of its Text class (email, URL, postal code, phone, person name or free text, from pattern shares). Every random stream is seeded by (seed, table, purpose).
- **Fidelity** ([ticket 103](../.wayfinder/103-dm-fidelity-metrics.md)): every run also generates with the independent-marginals baseline, never written (`generate --no-baseline` leaves it out), and the record holds both generators' named metrics in [0, 1]: per column (1 - KS or 1 - total variation, and null rates), per pair of columns (Spearman or contingency similarity), per Relationship (children per parent) and per cross pair: a parent's column against a child's, over the child rows joined to their parent (issue 55). It also holds which of the columns generated as unique stay unique, and the share that do (issue 53); each pair of date columns ordered in every fitted row, within a table or across a Relationship, with the share of the copy's rows that break it; and each date column's weekday and month shares as a similarity (issue 62). There is no overall score and no pass bar.
- **Privacy risk** ([ticket 104](../.wayfinder/104-dm-privacy-audit.md)): generators are fitted on 80% of each table's rows, and the other 20% serve only this audit. Per table, the record holds the exact-copy rate, the rare-copy rate beside its held-out natural rate, the distance-to-closest-record share with its 95% interval and the held-out row count, a distance attack's membership-inference AUC with its bootstrap interval (issue #59, reported only), and how many rare labels carry over, with warnings that never block the run. These are risk measurements, not a privacy guarantee; see [THREAT_MODEL.md](THREAT_MODEL.md).
- **Integrity:** any duplicate Key or orphaned value fails the run before anything is written.
- **Output** (`--out-format`, issue 58): a new SQLite file with the Keys and Relationships declared; a new Parquet folder with one file per table and `manifest.json`, which holds each file's SHA-256 and the Keys and Relationships; or a new PostgreSQL database, created by name, with the keys declared. The JSON record goes beside a file or folder, or to `~/.datafoundry/datasets/` for a database. Nothing is overwritten, and the source is never the target. The SHA-256 is the SQLite file's, the manifest's, or for PostgreSQL a digest of each table's rows sorted as text (see `PostgresDatasetWriter`). Typed outputs take their column types from the values' Python types; Parquet writes decimals as doubles, as SQLite does. The record is then stored in `synthetic_dataset` ([ticket 108](../.wayfinder/108-dm-persistence.md)), last, so a stored record always has its data. `dataset report <id>` rebuilds `dataset.json` and the offline `dataset.html` from the stored record: the page follows the run report's rules (CSP, no fetches, names inserted as text) and shows scores, counts and the record's aggregate charts (binned shares, labels seen in at least k source rows, correlations), never a row ([ADR 0008](adr/0008-data-mirage-shows-aggregate-values.md)). Fitted parameters are never stored: they hold source values.
- **Versions** ([ticket 110](../.wayfinder/110-dm-dataset-versions.md)): `generate --series <name>` makes the copy a DatasetVersion of that user-named series, with the series' latest as its parent, looked up just before the record is stored; a series holds one source's datasets. The series and parent are two nullable columns of `synthetic_dataset` (migration 0006), so no stored row changes. `dataset diff <a> <b>` prints the lineage (series, parent, run, snapshot), the config fields that differ, row counts, the median of each Fidelity metric family and the worst table's Privacy-risk measurements, old and new with their delta.

## Simulating a failed pipeline run

```
autopsy simulate --scenario <id> --seed N --magnitude mild|severe|x --out <dir> [--source <sqlite>]
  Chinook (schema_archaeologist.api.prepare_benchmark, or --source: a file with its tables,
           such as a Data Mirage copy; no data_mirage import, ticket 219)
    -> 7 healthy runs + 1 with the failure injected
  each run: a daily invoice sample as CSV batches -> 6 DuckDB Jobs on a simulated clock
            -> OpenLineage RunEvents -> healthy-NN.jsonl, failing.jsonl, truth.json
```

- **The pipeline** ([ticket 203](../.wayfinder/203-pa-mvp-scope.md)): four ingest Jobs land Chinook's customers, tracks, invoices and invoice lines into staging; `join_sales` joins three of them; `build_revenue_report` joins the sales with the customers. Healthy runs differ by the invoice sample and a little null drift.
- **Failure scenarios** ([ticket 206](../.wayfinder/206-pa-evaluation.md)): 21 in `evaluation/scenarios.json` (manifest version 2): six failure classes at three nodes each, and three `late_start` scenarios ([ticket 211](../.wayfinder/211-pa-symptom-first-cases.md)). The injection changes the data or the Job; what happens downstream is whatever the SQL does. In a `late_start` scenario an ingest Job starts hours late, while the Jobs downstream run on their schedule and read its output empty. So a symptom's event comes before its cause's.
- **Events** ([ticket 204](../.wayfinder/204-pa-event-ingestion.md)): each Job emits START and COMPLETE or FAIL with schema, row counts, file counts and per-column null, distinct and orphan counts. They hold statistics, never row values. A killed Job has no terminal event.
- **Reading** (`read_workflow_run`): every line must validate, or the file is rejected whole. Exact duplicates are dropped and counted, events are ordered by `eventTime`, and the job runs and LineageEdges are rebuilt from them.
- **Ingest** (`autopsy ingest <file>`, [ticket 209](../.wayfinder/209-pa-interface-persistence.md)): the same reading, then one transaction stores the WorkflowRun in `workflow_run` and each event, as received, in `execution_event`. A file whose WorkflowRun is already stored is refused, so events are never stored twice. Job runs and LineageEdges are never stored; they are rebuilt from the events. `ingest.completed` carries ids and counts; an `errorMessage` is stored but never logged.
- **Investigate** (`autopsy investigate <workflow-run-id>`, [ticket 210](../.wayfinder/210-pa-ranking-method.md)): the healthy runs are the Workflow's last 30 COMPLETE runs that started earlier, without any run whose own Investigation has an accepted Suspect; with fewer than 5 it refuses. The window, the minimum, each run left out with its reason and the number of older runs are stored with the Investigation. Each job run and each source dataset is a node. Detectors compare the failed run with the healthy runs: a robust z (median and MAD, with a floor per unit) on start offsets, row counts, null rates and distinct ratios; orphan counts and key maxima only above the healthy maximum; and binary checks for a schema diff, an absent input or fewer files than any healthy run read, and a FAIL or unfinished Job. A node whose anomalous upstream node deviated earlier is explained, and its score is multiplied by 0.2. A deviation begins at its onset: a late start, at the time the Job was due (algorithm version 2, [ticket 211](../.wayfinder/211-pa-symptom-first-cases.md)). Every node is stored as a ranked Suspect with Evidence citing ExecutionEvent ids, in `investigation` with the config and algorithm version; the CLI prints the top 3 at a score of at least 0.3, or "No anomaly found". `investigation.started`, `.completed` and `.failed` carry ids, counts and a duration.
- **Report** (`autopsy report <investigation-id>`, [ticket 209](../.wayfinder/209-pa-interface-persistence.md)): `investigation.json` and an offline `investigation.html`, rebuilt from the stored Investigation and the WorkflowRun's events. The page draws the lineage as an inline SVG laid out server-side, one column per depth, with every Suspect, and the Evidence of those at or above the threshold. Like `diff.html` it runs no script and fetches nothing.
- **Evaluate** (`autopsy eval [--holdout]`, [ticket 206](../.wayfinder/206-pa-evaluation.md)): for each seed, 7 healthy runs, 5 healthy controls and every Failure scenario at each magnitude, ranked in memory with no app database. It reports AC@1, AC@3, Avg@3, Chance@3, Lift@3, class accuracy, the false-positive rate on the controls, evidence coverage and latency, against three baselines (blame the symptom, the earliest anomaly by `eventTime`, random) and the versioned `PassBar`, with each miss classed. `autopsy_evaluation.json` and an offline `autopsy_evaluation.html`, drawn without script, hold scores, counts and node ids only. The benchmark seeds are 0-2; `--holdout` scores 5 unseen seeds at 2 unseen magnitudes, once per release. CI runs it on each push to main; a missed bar does not fail the job.
- **Narrate** (`autopsy narrate <investigation-id> [--model]`, [ticket 208](../.wayfinder/208-pa-llm-role.md)): optional. The top 3 Suspects at or above the threshold go to a local Ollama model, pinned by digest, at temperature 0, as Evidence only: event aliases instead of ids, no times, numbers as rounded in the prompt. The answer's JSON schema is narrowed to those Suspects and aliases, and `check` rejects an answer that fails to parse, names another leading cause than the rank 1 Suspect, cites another Suspect's event, or quotes a number its Suspect's Evidence does not hold. One transaction stores the call in `model_invocation` and the Narration, valid or failed, in `narration`; the Investigation never changes. With Ollama down it stores nothing and exits 1. `narration.completed` carries ids, the model digest, the failure class, tokens and latency, never the model's text. `autopsy narrate-eval --model` narrates the 126 benchmark cases, or with `--holdout` ticket 213's 126 held-out cases, and scores validity and agreement against ticket 208's bar; it runs locally, never in CI ([AI_ENGINEERING.md](AI_ENGINEERING.md)).

## State

- **App database:** PostgreSQL, from `DATAFOUNDRY_DATABASE_URL`, migrated by Alembic. At migration `0015` it has 26 tables: Schema Archaeologist's `workspace`, `data_source`, `schema_snapshot`, `analysis_run`, `column_profile`, `claim` and `verdict`; Data Mirage's `synthetic_dataset`, which has no foreign key into Schema Archaeologist's tables (rule 2); Pipeline Autopsy's `workflow_run`, `execution_event`, `investigation`, `narration` and `model_invocation` (migration 0004) and `suspect_verdict` (0011); ContractBreaker's `contract`, `contract_run`, `contract_violation` and `contract_verdict` (0007), `contract_run_report` (0009) and `contract_run_request` (0012); and Intent Compiler's `intent`, `intent_plan`, `intent_approval`, `intent_model_invocation`, `plan_run` and `plan_run_event` (0010). Nested documents are JSONB, validated by Pydantic and carrying a `schema_version` ([ADR 0003](adr/0003-hybrid-app-state-with-trigger-immutability.md)).
- **Immutability (rule 10):** triggers raise on UPDATE, DELETE and TRUNCATE of every table except `workspace` and `data_source`. Repositories offer no update or delete, except of a DataSource's production flag, which is a setting.
- **Files under `~/.datafoundry/`:** JSONL logs, one per invocation; reports; evaluations; the benchmark cache; SyntheticDatasets' SQLite files, Parquet folders and JSON records under `datasets/`; and Intent Compiler's run folders under `intent-runs/`.
- **Sources** are only ever read: read-only transactions on PostgreSQL, and `mode=ro` on SQLite. The one database DataFoundry writes data into is a SyntheticDataset's new PostgreSQL output, which it creates itself.

## Events and IDs

Every invocation gets a `trace_id`, stamped on every log line by a filter that `apps/cli` installs. Events are stdlib `logging` records with an `event` field, written as flat JSON lines ([ticket 013](../.wayfinder/013-events-and-execution-ids.md)). Run and phase lines also carry the run ID; generation lines carry the dataset ID. The domain layer logs nothing, and no line holds a value.

Every stored run and evaluation also names the Git commit of the code that made it, as `code_commit`, with `-dirty` after the hash when code in the checkout had uncommitted changes. `apps/cli` and the release scripts read it once, as a command starts (`datafoundry_cli/code_commit.py`), and pass it down; no module calls Git. It is an optional field in the JSON each module already stores, so it needed no migration, and it is empty outside a checkout. Reports and lists show an empty one, and any run stored before 2026-12-23, as "not recorded". Beside it, a run keeps its module's version where it always did; between releases that is a development version ([RELEASE.md](RELEASE.md#after-a-release)).

## Evaluation

`datafoundry eval` uses in-memory repositories and never touches the app database. It works as follows ([EVALUATION_STRATEGY.md](EVALUATION_STRATEGY.md)):

1. It prepares each benchmark once: a stripped SQLite file, or a stripped database on the server in `DATAFOUNDRY_BENCHMARK_DATABASE_URL`.
2. It runs inference once per benchmark.
3. It scores each one with a fold model trained on the others.
4. On PostgreSQL, it also scores each dirty variant.
5. It refits every fold once per left-out feature for the ablation.
6. It writes `evaluation.json`, `evaluation.html` and the models.

The shipped model in `scoring_models/` is copied from such a run, which is a deliberate commit.

`datafoundry dataset eval` is Data Mirage's evaluation ([ticket 106](../.wayfinder/106-dm-evaluation.md)). It also uses in-memory repositories. For each benchmark it takes the stripped copy and the declared Keys and Relationships as the blueprint. It then generates once per seed into a temporary directory and writes `mirage_evaluation.json`, which holds each seed's measurements, the mean and spread, and the bars missed.

## Pages

`run.html` and `evaluation.html` are rendered by Jinja2 in the infrastructure layer. Each inlines its script, its style and its data, and Cytoscape.js is vendored for `run.html`. A Content-Security-Policy forbids every fetch, and scripts run by nonce. Every name from a source is inserted with `textContent` ([THREAT_MODEL.md](THREAT_MODEL.md)).

## The public website

`apps/site` writes the website that GitHub Pages serves from `reports/`. It reads `reports/catalog.json`, a checked list of releases with no results in it, and each release's own evaluation JSON. It writes the pages, `reports/scorecard.json` and the README's results, and all of them are committed. `uv run datafoundry-site --check` fails when one is out of date, and so does a test in CI. The package imports `report_kit` and no module, so it sees only what the reports publish. [ADR 0023](adr/0023-the-public-site-is-generated-from-release-reports.md) has the reasons, and [RELEASE.md](RELEASE.md#publish-the-results) the steps.

```
reports/catalog.json   ──┐
                         ├─> results.py, demos.py ──> build.py ──> reports/*.html, scorecard.json, README.md
reports/**/*.json      ──┘      refuse what disagrees                 committed, compared in CI, served by Pages
```

## Not here yet

There is no worker. The HTTP API browses and records Verdicts only: analysis, generation, investigation, running a ContractRun or replaying a Violation, and compiling, approving and running an Intent stay CLI commands. A model is asked only by `autopsy narrate`, a separate command over a stored Investigation; by `analyze --narrate`, which completes without it when Ollama is down; by `intent compile --request`, whose `--file` form asks none; and by the evaluations of these three (`autopsy narrate-eval`, `narrate-eval` and `intent eval`). Nothing else needs Ollama (rule 11).
