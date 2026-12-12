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
