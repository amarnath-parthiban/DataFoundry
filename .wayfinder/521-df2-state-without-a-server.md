---
id: "521"
title: Keeping state without a server
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "500"
blocked_by: []
---

## Question

The first user installs once, runs one command with no database server, and finds their Verdicts the next day ([The first user and the first workflow](505-df2-first-user-and-workflow.md)). Where does that state live?

- Today every command but `demo` needs PostgreSQL. `demo` keeps its state in memory and loses it at the end. ADR 0003 puts the app state in PostgreSQL, with triggers that refuse changes to stored records.
- Options: a SQLite file as a second app database; PostgreSQL started and managed by DataFoundry itself; or results and Verdicts kept as files and loaded into the in-memory stores.
- How immutability (rule 10) is kept without PostgreSQL's triggers.
- Whether both kinds of state are supported from then on, and what that costs in migrations and tests.
- Whether only Schema Archaeologist works this way, or every module.
- Whether state can move from the local form to PostgreSQL.

Needs an ADR, which may amend ADR 0003.

Needs the maintainer's decision: the form of storage, and which modules it covers.

## Resolution

Decided by the maintainer on 2027-01-01. [ADR 0026](../docs/adr/0026-local-app-state-in-a-sqlite-file.md) has the reasons, the trial behind them and what was turned down. It amends ADR 0003.

- **Form:** one SQLite file, used when `DATAFOUNDRY_DATABASE_URL` is not set.
- **Immutability:** triggers in the file. They stop mistakes, not the file's owner.
- **Modules:** Schema Archaeologist only. The other four still need PostgreSQL and say so.
- **PostgreSQL:** stays supported, with the same storage tests on both. State does not move between the two.
- **Upgrades:** DataFoundry upgrades the local file by itself, after saving a copy, and says so. PostgreSQL migrations still wait for the maintainer's yes.
- **Place:** one file for each user, in the application data folder, created on first use. `status` prints its path, and a setting can move it.

Left for the build: results of a wide schema in the file, and two programs writing at once. The trial covered neither.
