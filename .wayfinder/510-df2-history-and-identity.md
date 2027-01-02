---
id: "510"
title: History: what did we know, and when
labels: [wayfinder:grilling]
status: open
assignee:
parent: "500"
blocked_by: ["509"]
---

## Question

How does DataFoundry answer "what did this look like then, and why did we believe it"?

- What exists: SchemaSnapshots, AnalysisRuns and their Evidence are immutable, and Verdicts are append-only with `decided_by` and `decided_at`. ADR 0020 notes that no command yet works out an earlier SchemaGraph.
- Is history computed from those records at read time, or stored as a graph of its own?
- Two times matter: when something was true in the source, and when DataFoundry learned it. Are both needed?
- Identity: today a renamed asset is a new asset. Does a rename stay that way, become an inferred claim a person can accept, or need another rule? The same for a column.
- Which of the proposal's history questions the first user needs, from ticket 505.
- Settled by [Keeping state without a server](521-df2-state-without-a-server.md): whatever is stored must work in PostgreSQL and in a local SQLite file, so each new table is written and tested twice.
- Settled by [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md): the graph covers one DataSource, and every reference to an asset includes its source's ID. A claim about a column needs a rule here for which column it is from one snapshot to the next.

Needs the maintainer's decision: the identity rule. Stored history would need a migration, which is applied only on request.

## Waits for

- [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md)
