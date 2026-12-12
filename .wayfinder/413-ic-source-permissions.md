---
id: "413"
title: Per-table permissions and production sources
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "400"
blocked_by: ["406"]
---

## Question

Issue #185. In the MVP any registered DataSource may be read, always read-only, and registering is the only permission (ticket 406). Should a workflow's reads be limited per table, or a source be marked as production so that it is never read?

## Resolution

Decided by the maintainer on 2026-12-11.

- **Not now.** Nothing is built until a source that is not a copy is plausible. The docs keep telling people to register a reader role on a non-production copy.
- **First step when built: a production flag only.** It is a catalog fact of the DataSource, set and read through Schema Archaeologist's `api` (ADR 0004), and it binds every module: `analyze`, `generate`, Intent Compiler and the rest refuse to read a flagged source. It needs a migration, applied only when the maintainer asks.
- **Per-table limits, if ever:** tables only, no columns, declared in the app database, never in a file inside a workflow.
