---
id: "012"
title: Module boundaries and shared packages
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: []
---

## Question

For the Schema Archaeologist MVP, which code lives in `modules/schema_archaeologist/` and which in `packages/`? The rule is "promote into `packages/` only when at least two modules need it", yet the glossary's entities are shared and Data Mirage will reuse profiling and the relationship graph. Decide:

- Where the glossary entities' Pydantic classes, the repositories and the persistence layer (tables, triggers, Alembic) live.
- Where the CLI (`datafoundry`), the DuckDB profiling engine and the evaluation harness live.
- What the module's public interface is (the use-case functions from [Phase 1 interface](009-phase1-interface.md)), and how the dependency rules (CLAUDE.md rules 1-3, 8) are enforced.

Terms are defined in GLOSSARY.md.

## Resolution

Grilled 2026-11-28. Inputs: [Phase 1 interface](009-phase1-interface.md), [Persistence of snapshots, runs and results](010-persistence.md). The ownership choice is recorded in [ADR 0004](../docs/adr/0004-schema-archaeologist-owns-the-catalog.md).

- **`packages/` starts empty.** Everything lives in `modules/schema_archaeologist/`: the glossary entity classes, DataSource registration, snapshotting and snapshot diff, the DuckDB profiling engine, persistence and the evaluation harness. Data Mirage will reach these through Schema Archaeologist's public interface. Code is promoted only when two modules need the code itself.
- **CLI:** `apps/cli` is a composition root. It is one flat Typer app (`source add`, `snapshot`, `analyze`, ...) with no module prefix. It owns argument parsing, printing IDs and exit codes, and calls only the module's `api`.
- **Public surface:** `schema_archaeologist.api` exports the use-case functions, the read models (domain Pydantic classes, re-exported) and one factory that wires the default adapters. Nothing outside the module imports anything else from it.
- **Layers:**
  - `domain`: pure functions over immutable inputs. It holds the entity classes, candidate generation and pruning that profiles alone can decide (type, range, distinct count), features, scoring from known coefficients, joint selection, reconciliation, Finding derivation and snapshot diff.
  - `application`: the use cases. They orchestrate through two ports: `SchemaReader` (structure) and `DataProbe` (column profiles, containment ratios for a batch of candidates, uniqueness of a column set). They also use the repositories.
  - `infrastructure`: SQLAlchemy reflection; one DuckDB `DataProbe` that attaches PostgreSQL or SQLite; PostgreSQL and in-memory repositories; the HTML and JSON report writer; the model-file loader; the SQLAlchemy table definitions and immutability triggers.
  - `evaluation`: the ground-truth loader, stripping, dirty variants, baselines, metrics, ablation and training.
- **scikit-learn:** used only for training in `evaluation/`. The domain scores by hand (dot product plus sigmoid) from the model file's coefficients. One test checks the two agree.
- **Migrations:** one linear Alembic history for the whole app database. `env.py` sets `target_metadata` to the list of every module's metadata. Its location is decided in [Repo skeleton, packaging layout and CI](014-repo-skeleton.md) (amended there: `migrations/` at the repo root, `api` also exports the module's `metadata`, and `env.py` reads `DATAFOUNDRY_DATABASE_URL`).
- **Configuration:** only `apps/cli` reads configuration: environment variables such as `DATAFOUNDRY_DATABASE_URL` and each DataSource's password variable. It passes plain values to the factory. There is no config file and no pydantic-settings until a second app needs them.
- **Module dependencies:** a module may import another module's `api` only. Schema Archaeologist imports no other module, so Data Mirage depends on it, never the reverse.
- **Enforcement:** import-linter contracts, run with lint (checked against the stable docs on 2026-11-28):
  - A layers contract: `evaluation`, then `infrastructure`, then `application`, then `domain`.
  - A forbidden contract with `include_external_packages = True`. It keeps `sqlalchemy`, `duckdb`, `typer`, `fastapi`, `sklearn` and the template engine out of `domain` and `application`. Only top-level package names can be forbidden.
  - A forbidden contract with `allow_indirect_imports = True`. It stops `apps/*` from importing the module's internals.
  - Added later: `packages` never imports `modules` (once `packages/` exists), and modules import each other only through `api` (once Data Mirage exists).
