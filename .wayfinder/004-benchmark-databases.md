---
id: "004"
title: Ground-truth benchmark databases
labels: [wayfinder:research]
status: closed
assignee:
parent: "000"
blocked_by: []
---

## Question

Which freely licensed sample databases have known keys and relationships usable as ground truth (for example Chinook, Pagila, Northwind, TPC-H, AdventureWorks)? How do we load them into PostgreSQL and SQLite, and how do we strip their declared constraints to make inference tests?

## Resolution

Findings: branch `research/benchmark-databases`, file [`research/benchmark-databases.md`](https://github.com/amarnath-parthiban/DataFoundry/blob/58c5cb0/research/benchmark-databases.md) (commit `58c5cb0`, never merged; pushed 2026-11-30 so the findings stay reachable).

- **Starter set:** Chinook (MIT), Pagila (PostgreSQL License), Northwind via `pthom/northwind_psql` (Ms-PL), AdventureWorks 2014 (MIT repo; the hard case, with about 70 tables and composite keys), and TPC-H.
- **TPC-H/TPC-DS:** the TPC EULA bars redistribution. Commit only the generator scripts and the ground-truth JSON, never the data. TPC-H's prefixed column names make it a hard naming case.
- **Skip for now:** JOB/IMDB and the Stack Exchange dump. MusicBrainz and the CTU repository are stretch, download on demand.
- **Stripping:** for PostgreSQL, read `pg_constraint`, then drop FKs, then PKs and unique indexes. For SQLite, read the PRAGMAs, then rebuild each table. Ground truth is one JSON file per database, with a fixed counting rule.
- **Gaps:** only Chinook ships as SQLite, so the others need a PostgreSQL-to-SQLite copy. Table and FK counts are approximate (about ±1).
