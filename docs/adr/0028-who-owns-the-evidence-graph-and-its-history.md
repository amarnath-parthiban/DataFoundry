# 28. Schema Archaeologist owns the Evidence Graph, and its history is computed

Date: 2027-01-02. Status: accepted. The maintainer decided its points on 2027-01-02, in tickets [510](../../.wayfinder/510-df2-history-and-identity.md) and [511](../../.wayfinder/511-df2-graph-ownership.md). Not built yet. It keeps [ADR 0004](0004-schema-archaeologist-owns-the-catalog.md) and [ADR 0020](0020-schema-graph-contract.md) as they are, and follows [ADR 0027](0027-what-the-evidence-graph-holds.md).

## Context

The Evidence Graph is everything DataFoundry knows about one DataSource, read from records that exist. Two questions were left: which code owns it, and how it answers what was known at an earlier time.

Every record it reads (SchemaSnapshots, AnalysisRuns, claims, Evidence, Verdicts) is Schema Archaeologist's. In Phases 0 to 2, no other module has anything to write to it. Those records are immutable or append-only, and carry their times.

Today a renamed asset counts as a new one.

## Decision

- **Schema Archaeologist owns the Evidence Graph.** Other modules read it through that module's `api`, and none writes to it.
- **History is computed when it is read.** No graph is stored.
- **A rename is a claim.** Until a person accepts it, the renamed table or column is a new one. DataFoundry may propose the claim with its Evidence, and never applies it by itself.

## Alternatives

- **The graph's models in a package under `packages/`.** Code moves there when two modules need it, and only one fills this.
- **A module of its own.** It would read all its data from Schema Archaeologist.
- **A stored graph.** A second copy of records that cannot change, with a migration for two databases.
- **Renames applied automatically.** A wrong match would carry a person's Verdicts over to another table, and nobody would see it.

## Consequences

- No migration is needed for the graph or its history. Storing an accepted rename will need one.
- Reading an old state costs the work of computing it. That was not measured.
- If Phase 3 gives another module something to write, this decision is opened again.
