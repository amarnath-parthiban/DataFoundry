---
id: "006"
title: Phase 1 stack and dev environment
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["002"]
---

## Question

For phase 1: which Python version and package manager? PostgreSQL or SQLite for app state? Is Dagster needed yet? Which blueprint stack items are deferred?

## Resolution

Machine facts checked on 2026-11-28: Windows 10 build 19045, 32 GB RAM, RTX 4070 Ti SUPER (16 GB VRAM), Python 3.13.17, Ollama installed, git 2.24.1, no uv, Docker or PostgreSQL.

- **Package manager and Python:** uv workspaces with one `uv.lock`; Python 3.13 pinned for the whole workspace. See [ADR 0001](../docs/adr/0001-uv-workspaces.md).
- **Development environment:** code runs natively on Windows. PostgreSQL runs in Docker Engine inside WSL2 through `docker compose`, reached from Windows at `localhost:5432`. Docker Desktop is skipped: Docker supports only Windows versions in Microsoft's servicing timeline, so Windows 10 is likely unsupported (not stated outright). The same compose file serves reviewers on Mac and Linux.
- **App state:** PostgreSQL with SQLAlchemy 2 and Alembic. Domain logic stays database-free behind repositories. The PostgreSQL server is needed anyway for the benchmark targets.
- **Profiling and inference engine:** SQLAlchemy reflection reads the structure; DuckDB runs the profiling and inclusion-dependency queries, attaching PostgreSQL and SQLite through its extensions. Pandas and Polars are not core dependencies. See [ADR 0002](../docs/adr/0002-duckdb-profiling-engine.md).
- **Quality tooling:** ruff for lint and format, strict mypy, pytest with Hypothesis.
- **Mutation testing:** mutmut 3 on domain and inference code only (not adapters), in a scheduled or manual CI job on Linux and locally in WSL2. mutmut 3 needs `fork`, so it does not run natively on Windows. Publish the mutation score; set a minimum score only after the first baseline.
- **Deferred:**
  - FastAPI and React, to Phase 1 interface.
  - Dagster, OpenLineage, OpenTelemetry, SDV and Schemathesis, to the modules that need them.
  - Ollama, to the LLM-role fog.
  - sentence-transformers, to Schema Archaeologist MVP scope.
- **Setup checklist:** upgrade Git for Windows; install uv; enable WSL2 and install Docker Engine plus the compose plugin inside it.
