---
id: "521"
title: Keeping state without a server
labels: [wayfinder:grilling]
status: open
assignee:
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
