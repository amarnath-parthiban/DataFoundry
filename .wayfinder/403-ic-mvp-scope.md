---
id: "403"
title: Intent Compiler MVP scope
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "400"
blocked_by: ["401", "402"]
---

## Question

What can an Intent Compiler MVP workflow do, and on what data? Fit it to a budget the maintainer sets (the earlier modules took about 50–130 hours; ContractBreaker's was about 60). Decide:

- The data a workflow reads: a DataSource Schema Archaeologist registered, a Data Mirage copy, files (CSV, Parquet), or a fixed demo database. Whether it may ever read a production source.
- What a workflow may produce: a result table, a report file, an export to a folder, a write to a database. Which of these are in the MVP and which wait.
- Whether the LLM front end is in the MVP at all, or the MVP is the written workflow language, IR, validation, planning and execution, with the LLM front end next (rule 11 makes the second path work on its own).
- The brief's example ("customers with overdue invoices, grouped by region, outstanding balances, validated, exported as a report") as the demo, or another one.
- What the brief's stretch (optimizing a plan: dropping redundant operations, reordering safe ones) means for the MVP: in, or a later issue.

Needs the maintainer's decision: the budget, the data a workflow may touch, and whether the LLM is in the MVP.

## Resolution (2026-12-11)

The maintainer decided on 2026-12-11, after the research of 401 and 402.

- **Budget:** about 60 hours, as for ContractBreaker. That fits the brief's 10–15 typed operations and one demo. Later tickets are scoped to it.
- **Data a workflow reads, always read-only:** a DataSource Schema Archaeologist registered (SQLite or PostgreSQL), and local CSV or Parquet files. DuckDB reads both (ticket 401). A Data Mirage copy can be read when it is written as SQLite or Parquet and registered or named like any other source, but it gets no special path. No production source in the MVP: 406 decides how a source is marked as one a workflow may read, and that a source is never written.
- **What a workflow produces:**
  - a result table, shown to the user and kept with the run;
  - an offline HTML report built with `report_kit`;
  - an export of the result as CSV or Parquet into a new folder, which must not exist yet (rule 10's no-overwrite, as the release scripts do).
  Writing to a database is later, not in the MVP. It needs ticket 406's approval and new threat-model work.
- **The LLM front end is in the MVP**, with its evaluation (rule 6, ticket 409). The way in by a written workflow (ticket 405 picks JSON or YAML of the IR, or a small grammar) is in too, and works alone with Ollama down (rule 11). The model only fills in the IR. The IR is then validated, planned, shown and approved where needed, like a written one. The model is local and pinned by digest, through `packages/ai` (ticket 401's recommendation; ticket 405 decides).
- **Demo:** Northwind late orders. The request is: "customers with orders shipped after the required date, grouped by country, with the late order value, checked, exported as a report". It is the brief's overdue-invoice example on data the repository already benchmarks. Chinook has no due dates. Northwind (`pthom/northwind_psql`) is a PostgreSQL dump: it runs on a PostgreSQL server or on the SQLite copy made from one (`prepare_sqlite_copy`, ticket 008). Tickets 408 and 409 decide how tests and the evaluation get it without a server. Chinook, which runs on SQLite natively, stays available for tests that need no server.
- **Optimizer: one simple pass is in the MVP.** It drops a redundant operation, such as a repeated filter or a projection whose columns a later step already drops. Every rewrite is tested to give the same result as the plan before it. Reordering operations is later. The plan shown for approval is the one that runs, after the pass, so a person never approves something other than what executes. Ticket 404 decides which operations the pass knows, and 407 where it sits in the compiler.
- **Later, not in the MVP:** writes to a database; reading a production source; reordering in the optimizer; other demos.
