# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Status

Phase 1: Schema Archaeologist's `analyze` infers, scores, selects and reconciles Keys and Relationships, derives Findings and labels each table's role by rules (ticket 016; check on claim kinds in migration `0005`), scored by a model trained on five benchmarks. `eval` runs leave-one-database-out on Chinook, TPC-H, Northwind, Pagila and AdventureWorks (PostgreSQL), with dirty variants and a feature ablation, and writes `evaluation.html`. `report` writes `run.json` and an offline `run.html`; `run diff` writes `diff.json` and `diff.html` comparing two runs' claims by subject; `verdict` records accept or reject (migration `0002`), and a rejected claim is not selected again in later runs of its source (ticket 017); `export` prints accepted claims as DDL, DBML or Mermaid and can try the DDL on an empty shadow database. `analyze --narrate` asks a local Ollama model, pinned by digest, to explain each selected Relationship and keeps an answer only if every number and name in it is in the Evidence (ticket 018); `narrate-eval` scores a model, locally only. The Ollama adapter and the shared checks are in `packages/ai` (ADR 0014). `scripts/latency.py` times TPC-H SF1. Releases 0.1.0 and 0.2.0 are tagged. Data Mirage's map (`.wayfinder/100`) is closed; `generate` writes a relational SQLite copy (or, with `--out-format`, a Parquet folder or a new PostgreSQL database; issue 58) from a Gaussian copula per table, with `--scale` multiplying row counts by each table's Role (issue 57), and a JSON record with the Fidelity of the copula and the independent-marginals baseline and the Privacy risk measured against a 20% holdout, and stores the record in `synthetic_dataset` (migration `0003`); `dataset report` rebuilds `dataset.json` and an offline `dataset.html` from it. The page draws the record's aggregate charts (binned shares, common labels, correlations; ADR 0008). `generate --series <name>` adds the copy to a user-named series as a DatasetVersion whose parent is the series' latest, and `dataset diff` prints two datasets' lineage, config, row counts and Fidelity and Privacy-risk deltas (ticket 110, migration `0006`). `dataset eval` runs the benchmarks through generation with three seeds against the ticket 106 pass bar (version 3, privacy measured against chance, small tables unjudged) and writes `mirage_evaluation.json`. `scripts/demo_mirage.py` is ticket 107's round-trip demo. `scripts/mirage_latency.py` generates TPC-H at a larger scale factor and records each phase's time and the peak memory (issue 65). Pagila keeps all 18 Relationships; the one it gained is gone since issue 53 generates source-unique columns as unique (measured on a SQLite copy of the dump). Rows are made through a `Generator` port (ticket 105); SDV plugs in there as an optional extra (`uv sync --extra sdv`, `--generator sdv`, ADR 0011), never a core dependency. An experimental `dp` generator (`--generator dp --epsilon <e>`, ticket 109, ADR 0013) adds differentially private noise to the modelled columns' value shares and rank correlations only; `scripts/dp_experiment.py` writes its fidelity-versus-epsilon curves to `reports/mirage/dp-experiment/`. Pipeline Autopsy's map (`.wayfinder/200`) is closed; ADR 0009 records its shape. `autopsy simulate` runs the simulated Chinook pipeline with one of 21 Failure scenarios and writes OpenLineage JSONL with `truth.json`; `autopsy ingest` stores one WorkflowRun and its ExecutionEvents (migration `0004`, all five of its tables), from the simulator or any OpenLineage producer such as Airflow, whose many-run file `autopsy split` divides (ticket 212); `autopsy investigate` ranks its lineage nodes as Suspects against the earlier healthy runs (tickets 210 and 211, algorithm version 2) and stores the Investigation, naming the failure classes whose detector had no input; `autopsy eval` scores it on 126 simulated cases, 3 of whose scenarios show a symptom before their cause (ticket 211), and healthy controls against ticket 206's pass bar and writes `autopsy_evaluation.json` and an offline page; `autopsy report` writes `investigation.json` and an offline `investigation.html` with the lineage graph; `scripts/demo_autopsy.py` is ticket 209's worked example; `autopsy narrate` asks a local Ollama model, pinned by digest, to explain the top 3 Suspects and keeps its answer only if it passes the checks against the Evidence (ticket 208, `docs/AI_ENGINEERING.md`), and `autopsy narrate-eval` scores a model on the 126 cases or, with `--holdout`, on ticket 213's held-out cases, locally only. Data Mirage 0.1.0's release reports are in `reports/mirage/v0.1.0/` (`scripts/mirage_reports.py`); it misses the rare-copy bar on AdventureWorks and on Northwind's seed 1. `serve` runs the local HTTP API (`apps/api`, FastAPI) on 127.0.0.1 only: read-only lists and reports plus Verdict posts with a CSRF token (ticket 019, ADR 0015); `apps/web` is a minimal Vite, React and TypeScript page over it. ContractBreaker's planning map (`.wayfinder/300`) is closed: the MVP is decided (API contracts only, the pinned Schemathesis CLI behind an adapter per ADR 0017, migration `0007`, no LLM). Built so far: `contract run` runs Schemathesis 4.35.0 in a subprocess against the shipped sample service (`modules/contract_breaker`, defects behind switches) or a loopback URL behind `--allow-local` (safe methods and ticket 310's budgets), and stores the Contract, the ContractRun and one Violation per failing check and operation, credentials and response bodies removed (migration `0007`, its four tables append-only), each replayed three times right after the run through Schemathesis's crash file and `st replay` (stored since migration `0008`); `contract replay <violation-id>` sends it again; `contract report <run-id>` writes `contract_run.json` and an offline, scriptless `contract_run.html` with the shared report kit, plus the run's regression test and CI report (Schemathesis's pytest file and junit report, kept since migration `0009`, credential blanked, response bodies kept); `contract verdict <violation-id> accept|reject` records a person's Verdict, the latest of which the report shows; `scripts/demo_contractbreaker.py` is ticket 309's worked example (the clean sample, then one defect found, replayed and reported); ticket 308's defect manifest (`evaluation/defects.json`, version 1: 18 development defects, 6 holdout, 3 known misses) is built as switches of the sample service; ContractBreaker's own checks (class 6: a GET changes nothing, a repeated PUT or DELETE has the same effect, the sample's declared invariant) run as Schemathesis custom checks loaded through `SCHEMATHESIS_HOOKS` (ADR 0017); `contract eval [--holdout]` runs ticket 308's benchmark (each defect alone in a fresh sample, 3 seeds, ContractBreaker and plain Schemathesis as the baseline, the clean service as control, cases in parallel) and writes `contract_evaluation.json` and an offline page against pass bar version 1. Decisions live in `.wayfinder/` (closed planning maps `000`, `100` and `200`; each ticket's Resolution is authoritative) and `docs/adr/`. Future work is tracked as GitHub issues (#36 onward; labels `module:*`, `area:*`, `needs-decision`, `P1`-`P3`); an issue labelled `needs-decision` gets a wayfinder ticket or ADR before it is built. Read the relevant ticket before designing or building anything. `docs/background/` holds the original blueprint and module brief: historical, superseded where the map decided otherwise.

## Commands

Run from the repo root (uv workspace, Python 3.13):

- `uv sync` — install the workspace and dev tools.
- `uv run ruff check` and `uv run ruff format` — lint and format.
- `uv run lint-imports` — module boundary contracts (in `pyproject.toml`).
- `uv run mypy` — strict type check.
- `uv run pytest` — tests; `benchmark` tests are excluded. `postgres` tests skip unless `DATAFOUNDRY_TEST_DATABASE_URL` is set, and the `mysql` test unless `DATAFOUNDRY_TEST_MYSQL_URL` is (both fail in CI instead).
- `uv run pytest -m benchmark` — evaluation runs on benchmark databases. CI runs all five with `eval` and `dataset eval` weekly (`benchmark-full.yml`).
- `uv run python scripts/verify.py` — every check plus a CLI end-to-end run on a scratch database; see `docs/VERIFICATION.md`.
- `uv run alembic upgrade head` — apply migrations to `DATAFOUNDRY_DATABASE_URL`. Only when the user asks (rule 9).
- `npm ci`, `npm run dev` and `npm run build` (type check and bundle) in `apps/web` — the page over `uv run datafoundry serve`; CI builds it.
- `docker compose up -d` — PostgreSQL 18 on `127.0.0.1:5432`. On Windows, run it inside WSL2 and keep a WSL session open, or the VM stops. Use `127.0.0.1` in URLs, not `localhost`.
- mutmut needs `fork`: run `uv sync --group mutation`, then `uv run --no-sync mutmut run` from `modules/schema_archaeologist` or `modules/data_mirage` in WSL2 or Linux only; CI runs it weekly (`mutation.yml`) and fails under the minimum score in `docs/VERIFICATION.md`. Release reports in `reports/` are published to GitHub Pages on each tag (`pages.yml`).

Work on a branch and open a pull request; `main` takes squash merges only. Every change meets `docs/DEFINITION_OF_DONE.md`.

## What DataFoundry is

An AI-assisted data engineering and operational intelligence platform: one modular monolith with five independently usable modules. It is a portfolio piece first. Modules are built one at a time, and each must be evaluated and demoable before the next starts. Build order (decided in `.wayfinder/001-module-scope.md`, which revises the blueprint's order):

1. **Schema Archaeologist** (flagship) — discover, profile, and infer relationships in undocumented databases; versioned schema snapshots. MVP: PostgreSQL + SQLite. Core is statistical/structural inference, not LLM descriptions.
2. **Data Mirage** — synthetic relational data with fidelity and privacy auditing; reuses Schema Archaeologist's profiling and relationship graph. SDV is BSL-licensed, so it is optional, not core. Statistical similarity does not prove privacy.
3. **Pipeline Autopsy** (stretch) — evidence-backed root-cause ranking for pipeline failures, using OpenLineage. The LLM is an investigator, not the source of truth.

Planned, not scheduled:

- **ContractBreaker** — API and data contract testing built on Hypothesis and Schemathesis (wraps them, does not replace them). LLM proposes hypotheses; deterministic infrastructure decides pass/fail.
- **Intent Compiler** — natural language to typed IR to deterministic execution. The LLM is a front end to a conventional compiler; it never runs arbitrary SQL or Python.

Open planning decisions live in the wayfinder map at `.wayfinder/000-map.md`.

## Architecture

- Modular monolith with independently executable workers. Do not split into microservices.
- Stack: Python, Pydantic v2, SQLAlchemy 2, Alembic; Typer CLI (`datafoundry`) plus static HTML reports; a local FastAPI app and a React + TypeScript page (Vite) over it, read-only plus Verdicts (`.wayfinder/019-local-http-api.md`); PostgreSQL for app state, DuckDB for analytics; Ollama for local LLM inference; Dagster, OpenLineage, OpenTelemetry. Everything runs locally at $0.
- Target layout (create directories as needed, not all at once):
  - `apps/` — `cli` (composition root for `datafoundry`), `api` (the HTTP API `datafoundry serve` runs), `web` (its page), later `worker`
  - `packages/` — shared: `core`, `metadata`, `execution`, `ai`, `observability`, `integrations`
  - `modules/` — one folder per module. Most use `domain/ application/ infrastructure/ evaluation/`. `intent_compiler` uses `parser/ ir/ validation/ compiler/ runtime/ evaluation/`. `pipeline_autopsy` uses `ingestion/ reconstruction/ anomaly_detection/ root_cause/ recovery/ evaluation/`.
  - `tests/`, `benchmarks/`, `examples/`, `docs/`, `infra/`
- Shared entities and their vocabulary are defined in `GLOSSARY.md` (Workspace, DataSource, DataAsset, SchemaSnapshot, AnalysisRun, Key, Relationship, Finding, Evidence, Verdict, …). Use those terms, and reuse those entities rather than inventing module-local equivalents. Blueprint entities not yet in the glossary (Incident, …) are defined by the module that first needs them.
- Promote code into `packages/` only when at least two modules need it.

## Rules

1. Modules may depend on shared packages; shared packages never depend on modules.
2. Cross-module communication goes through documented interfaces or events.
3. Domain logic must not depend on FastAPI, React, or a specific database.
4. Validate every LLM response before it enters domain logic.
5. Every execution has a traceable ID; important operations emit structured events.
6. Every AI-dependent feature has an evaluation suite: versioned dataset, expected outcome, success criterion, model/config versions, latency, failure classification.
7. Every architectural change has a documented reason (ADR).
8. External integrations sit behind adapters.
9. Destructive actions require explicit authorization. Default to read-only DB access; ask before migrations.
10. Immutability: schema snapshots and dataset versions are immutable, execution events are append-only, findings keep their evidence. Never overwrite prior runs or incident data.
11. The platform must work without an LLM. Profiling, generation, testing, deterministic workflows, and event-based reconstruction must still function when Ollama is down.
12. Do not build a custom data catalog or fuzzing engine.

## Docs and Claude Code setup

- Keep this file concise. Put detailed procedures in `docs/` and `.claude/skills/`.
- `docs/ARCHITECTURE.md`, `docs/THREAT_MODEL.md`, `docs/RELEASE.md` and `docs/AI_ENGINEERING.md` exist: keep them current. The rest of the blueprint's planned docs were dropped; see `.wayfinder/014-repo-skeleton.md`.
- Subagents in `.claude/agents/`: `security-reviewer` (read-only; reviews a change against `docs/THREAT_MODEL.md` before a pull request or release) and `qa-engineer` (checks definition-of-done item 4, writes missing tests, edits test files only). Add another only when a flow uses it. Prefer skills, hooks, and subagents over adding MCP integrations.
- Hooks in `.claude/hooks/` (tested by `test_hooks.py`): `ruff_fix.py` formats each edited Python file. `guard.py` refuses a `gh pr merge` without `--squash --match-head-commit`, any command that could print `.env` or expand `POSTGRES_PASSWORD`, and heredoc scripts; it blocks `gh pr create` until `ruff check`, `ruff format --check` and `lint-imports` pass. `pr_created.py` asks Claude to turn on Auto-fix for each new pull request.
