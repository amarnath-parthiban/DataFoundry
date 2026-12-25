---
id: "414"
title: Writing a result to a database
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "400"
blocked_by: ["403", "406"]
---

## Question

Issue #184. The MVP writes a result table, an offline report and a CSV or Parquet export into a new folder (ticket 403). Should a Plan write its result to a database?

## Resolution

Decided by the maintainer on 2026-12-11.

- **Deferred.** "Never writes to a source" is a clean claim, and a Parquet export already covers the hand-off.
- **If built:** the only target is a new DuckDB or SQLite file, refused if the path exists, as export folders are. No PostgreSQL target, and a target is never a source.
- **Approval:** every Plan with a database write needs an Approval, whatever its source. The target needs a `GLOSSARY.md` term and `docs/THREAT_MODEL.md` an update before it is built.

**Taken up on 2026-12-24.** The maintainer asked for every open issue to be worked on, and the production flag ([ticket 413](413-ic-source-permissions.md)) came first. Built as decided above:

- **Two more formats of `export`,** `duckdb` and `sqlite`, and no new operation. The Step writes `data.duckdb` or `data.sqlite`, with one table, `data`, into its new folder under `--out`. The rules of [ticket 406](406-ic-validation-permissions.md) for exports therefore hold unchanged: an existing folder is refused, the folder appears only once every Step has succeeded, and the Plan always needs an Approval. `GLOSSARY.md` calls the file an ExportDatabase.
- **What an Approval covers:** the Plan's hash, and so the folder's name and the format. The `--out` folder is given at run time and is not covered, as for every export.
- **Never at a model's request.** The front end's schema and prompt version 2 are unchanged and offer CSV and Parquet only. An answer that names another format is refused with `database_from_request`, a miss as it was before. Offering it to the model needs a new prompt version and its own evaluation cases.
- **SQLite's types.** Decimals are stored as text, which keeps them exact. Whole numbers are stored as 64-bit numbers, and one that does not fit fails the run.
- **A run that cannot publish** (a folder of that name appeared after the check) is now a stored PlanRun that failed with `engine_error`, and the exports it had already renamed are removed. Before, the error ended the command and no PlanRun was stored. This holds for every format.
- **Existing Intents keep their hashes,** since the default format and the canonical JSON are unchanged. `schema_version` stays 1. An older DataFoundry refuses an Intent with a new format as malformed.
