# 01. Repository reconnaissance

Audit date: 2026-12-23. Audited commit: `origin/main` at `d61906737fdce3b2ec8bde561fec22a0c39fb946`.

This document records what was looked at, what was run and what was not. The other twelve documents rely on it for provenance. Findings are in [02](02_CURRENT_STATE_AUDIT.md).

## Evidence labels

Every document in this folder uses these labels.

| Label | Meaning |
|---|---|
| **Verified** | Seen directly in this audit: code read, a command run, a published result recomputed, or a page rendered. |
| **Documented** | Stated in the repository's own documents, tickets, ADRs or reports, and not checked independently. |
| **Inferred** | A conclusion drawn from verified or documented facts. It could be wrong. |
| **Uncertain** | The evidence is missing or conflicts. |
| **Recommended** | A proposal of this audit. It is not built and not approved. |
| **Maintainer decision required** | Only the maintainer may decide. This audit gives options and a recommendation, never the decision. |

File references are to the audited commit. Files marked "(main only)" do not exist on the branch that was checked out during the audit.

## Git state (Verified)

| Item | Value |
|---|---|
| Remote default branch | `main` = `d619067`, 2026-12-21, confirmed equal to the live remote with `git ls-remote` |
| Checked-out branch | `feat/mirage-cross-table-date-order` at `0b0bb07`, the single commit of draft pull request [#224](https://github.com/amarnath-parthiban/DataFoundry/pull/224) |
| Distance from `origin/main` | 1 ahead, 8 behind; merge base `3fcfff4` |
| Local `main` | `3fcfff4`, 8 commits behind the remote |
| Tracked modifications | None before or after the audit |
| Untracked files that existed before the audit | `.claude/launch.json`, `MORNING_SUMMARY.md`, `PROJECT_DECISION_REGISTER.md`, `PROJECT_MASTER_OVERVIEW.md`, `PROJECT_QUICK_REFERENCE.md`, `PROJECT_ROADMAP.md`, `decision-questions-2026-12-11.md`, `decision-questions.md` |
| Local branches and worktrees | About 130 branches, many with a deleted upstream, and 18 worktrees |

The checked-out branch is not the project's current state. It lacks `docs/STATUS.md`, `PRODUCT.md`, `DESIGN.md`, Intent Compiler 0.2.0, prompt version 2, the run diff and export API, and the page that `serve` hosts itself. **The audit therefore used an export of `origin/main` in a scratch folder** (`git archive`), and never switched the branch.

### Releases

| Tag | Commit | Date |
|---|---|---|
| `sa-v0.1.0` | `a6eb2c1` | 2026-11-30 |
| `sa-v0.2.0` | `ccf07fe` | 2026-11-30 |
| `dm-v0.1.0` | `361bd12` | 2026-12-02 |
| `cb-v0.1.0` | `e4dd02e` | 2026-12-10 |
| `ic-v0.1.0` | `85a17ec` | 2026-12-11 |
| `ic-v0.2.0` | `74af503` | 2026-12-18 |

Pipeline Autopsy has no release. The history holds about 165 commits by one author since 2026-11-28 (Documented).

### Open work on GitHub (Verified, read-only)

- Pull requests: #224 (draft, date order across Relationships, checks green), #145 and #144 (dependency updates open since 2026-12-06).
- Issues: #42 (P2) and #75, #78, #81, #83, #86, #153, #184, #185, #188, #214 (P3).

## Repository map

```text
apps/       cli (composition root, 1,672-line main.py), api (FastAPI on 127.0.0.1), web (React page)
packages/   ai, report_kit, source_access: 382 lines in all
modules/    schema_archaeologist, data_mirage, pipeline_autopsy, contract_breaker, intent_compiler
migrations/ Alembic revisions 0001 to 0011, 25 tables
scripts/    demos, latency runs, release reports, verify.py
reports/    published release reports, about 12 MB, served by GitHub Pages
docs/       architecture, threat model, evaluation strategy, AI engineering, release, verification, 19 ADRs
.wayfinder/ 55 or so planning tickets; each Resolution section is authoritative
.claude/    two subagents, three hooks and their tests
```

About 52,000 lines in 311 Python, TypeScript, CSS and template files (Verified by count). `packages/` holds only `ai`, `report_kit` and `source_access`; the `core`, `metadata`, `execution`, `observability` and `integrations` packages that `CLAUDE.md` names as a target layout do not exist.

## Components and responsibilities

| Component | Responsibility | Depends on |
|---|---|---|
| Schema Archaeologist | Owns the catalog (Workspace, DataSource, SchemaSnapshot). Profiles sources, infers and scores Keys and Relationships, derives Findings, records Verdicts, exports DDL, DBML and Mermaid | `source_access`, `ai`, `report_kit` |
| Data Mirage | Generates synthetic relational copies and measures fidelity and privacy risk | Schema Archaeologist's `api` |
| Pipeline Autopsy | Ingests OpenLineage events and ranks Suspects for a failed WorkflowRun | Schema Archaeologist's `api`, `ai` |
| ContractBreaker | Tests an OpenAPI service with Schemathesis, replays and stores Violations | No other module |
| Intent Compiler | Validates typed Intents, compiles them to Plans, needs an Approval, runs them on DuckDB | Schema Archaeologist's `api`, `ai` |
| `apps/cli` | About 45 commands; the only place that reads configuration | All module `api` files |
| `apps/api`, `apps/web` | Local read endpoints, one write (Verdicts), and a page over them | Module `api` files except ContractBreaker's |

Twenty import-linter contracts enforce these directions, and all twenty hold (Verified). [ADR 0003](../adr/0003-hybrid-app-state-with-trigger-immutability.md), [ADR 0004](../adr/0004-schema-archaeologist-owns-the-catalog.md) and [ADR 0006](../adr/0006-shared-read-only-source-access.md) give the reasons.

## Storage and migrations

- PostgreSQL holds app state: 25 tables over 11 migrations. Append-only tables carry triggers that refuse updates and deletes. `workspace` and `data_source` do not, by design (Documented).
- Foreign keys stay inside one module's tables. `synthetic_dataset.analysis_run_id` and `intent_plan.snapshot_id` point across modules without a constraint (Verified in `migrations/versions/0003_synthetic_dataset.py` and `0010_intent_compiler.py`).
- Migrations `0010` and `0011` are described as not applied anywhere (Documented). No migration was run in this audit.
- DuckDB does analytical work in temporary files. Every module also has an in-memory store, which makes demos and tests possible with no database.

## Build, test, CI and release

| Workflow | Trigger | Does | State on 2026-12-23 |
|---|---|---|---|
| `ci.yml` | Pull requests and `main` | Lint, format, boundaries, types, tests with PostgreSQL and MySQL, page build, benchmarks without AdventureWorks | Green |
| `benchmark-full.yml` | Weekly | All five databases and the Autopsy and ContractBreaker evaluations | Job green; several pass bars missed, which never fails CI by design |
| `mutation.yml` | Weekly | mutmut on two domain layers | **Schema Archaeologist's job failed on 12-07, 12-14 and 12-21**; Data Mirage's passes and has no minimum |
| `pages.yml` | Release tags | Publishes `reports/` | Green |

Actions are pinned by commit. Dependabot covers actions, npm and uv monthly.

## AI tooling

- Runtime: local Ollama only, with `qwen3:8b` and `gemma3:12b` pinned by digest in `packages/ai`. Temperature 0, seed 0, thinking off, output held to a JSON schema. No retry ([ADR 0014](../adr/0014-shared-ai-package.md)).
- Development: `CLAUDE.md`, the subagents `security-reviewer` and `qa-engineer`, and the hooks `guard.py`, `ruff_fix.py` and `pr_created.py`.

## Documentation inventory

| Document | State |
|---|---|
| [EVALUATION_STRATEGY.md](../EVALUATION_STRATEGY.md) (67 KB), [THREAT_MODEL.md](../THREAT_MODEL.md) (57 KB), [AI_ENGINEERING.md](../AI_ENGINEERING.md) (42 KB) | Detailed and mostly current. Hard to read end to end |
| [ARCHITECTURE.md](../ARCHITECTURE.md) | Stale counts: three modules, thirteen tables, migrations to `0009` |
| [DEFINITION_OF_DONE.md](../DEFINITION_OF_DONE.md), [RELEASE.md](../RELEASE.md), [VERIFICATION.md](../VERIFICATION.md) | Current and specific |
| ADR 0016 and 0018 | Both "proposed". ADR 0018's own condition for acceptance has been met |
| `docs/STATUS.md`, `PRODUCT.md`, `DESIGN.md` (main only) | Status is two dense paragraphs. The product statement says its own contents were inferred while the maintainer was away |
| `docs/background/` | Historical blueprint, superseded where the tickets decided otherwise |

## Evidence inventory

### Commands run in this audit

All ran on the scratch export of `d619067`, with no database URL set and with logs redirected.

| Check | Result |
|---|---|
| `ruff check`, `ruff format --check` | Pass; 416 files formatted |
| `lint-imports` | 20 contracts kept, 0 broken |
| `mypy` (strict) | No issues in 293 files |
| `pytest` (default suite) | 922 passed, 44 skipped, 20 deselected in 311 s |
| `npm ci --offline`, `npm run build` | Pass; 230 KB of script, 72 KB compressed |
| Local page over in-memory stores with copies of the cached Chinook and Northwind files | Rendered at 375, 1,024 and 1,440 px, light and dark; server stopped afterwards |
| Recomputed statistics from published evaluation files | See below |

The 44 skipped tests need PostgreSQL or MySQL. CI runs them on every change.

### Not run, and why

| Not run | Reason |
|---|---|
| PostgreSQL and MySQL tests, `scripts/verify.py`, benchmark tests | They create and drop databases on a shared server |
| Any sealed or retired holdout | Opening one needs the maintainer's authorization |
| Any model evaluation (`narrate-eval`, `intent eval`) | Not needed for the findings; needs Ollama and long runs |
| `autopsy eval`, `contract eval`, `contract run` | Published and CI results were used instead |
| Mutation testing | Needs Linux; the CI log was read |
| `latency.py`, `mirage_latency.py` | Long, heavy runs with published results |

### Published evaluations used

| Evaluation | Source | Commit or version | Data | Kind | Reproduced here? |
|---|---|---|---|---|---|
| Schema Archaeologist 0.2.0 | `reports/v0.2.0/evaluation.json` | `sa-v0.2.0` | Five benchmarks, leave one database out | Development | Statistics recomputed, run not repeated |
| Weekly full benchmark | CI artifact and log, 2026-12-21 | `49c7282` | Same, plus Data Mirage and ContractBreaker | Development | Log read |
| Schema Archaeologist holdout | `reports/v0.2.0/holdout.json` | `sa-v0.2.0` | CTU Financial | Holdout, now retired | Result file only |
| Data Mirage 0.1.0 | `reports/mirage/v0.1.0/` | `dm-v0.1.0`, bar version 2 | Five benchmarks, three seeds | Development | Not repeated |
| Data Mirage at SF1 | `reports/mirage/latency/` | See file | TPC-H, 8.66 million rows | Performance | Not repeated |
| Pull request #224 | Its description and ADR 0016 | `0b0bb07` | Five benchmarks, three seeds | Development, author-measured | Not repeated |
| Pipeline Autopsy | CI and [ticket 206](../../.wayfinder/206-pa-evaluation.md) | Weekly run | 126 simulated cases | Simulated | No committed release report exists |
| ContractBreaker 0.1.0 | `reports/contract/v0.1.0/` | `cb-v0.1.0`, manifest 1, seeds 0 to 2 | 18 defects, then 6 held out | Development and holdout | Raw detection recomputed |
| Intent Compiler 0.2.0 | `reports/intent/v0.2.0/` (main only) | `ic-v0.2.0`, prompt version 2 | 40 cases, then 15 held out | Development and holdout | Statistics recomputed |

No evaluation in the project uses real external production data. Pipeline Autopsy's and ContractBreaker's cases are simulated by the project itself. This limits every claim in this folder about real-world use.

## Limitations of this audit

1. Performance figures are the project's own, from one workstation. None was repeated.
2. The behaviour described for live PostgreSQL and MySQL sources comes from reading code, not from a running server.
3. The user interface was checked by rendering and measurement, not with users or assistive technology.
4. A single reviewer made this audit. The findings marked New deserve an independent reproduction before large work depends on them; [12](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md) puts a cheap check first in each stage for that reason.
5. Effort estimates are judgement, not measurement.
