---
id: "501"
title: Prior art for metadata graphs with history and evidence
labels: [wayfinder:research]
status: closed
assignee:
parent: "500"
blocked_by: []
---

## Question

How do existing systems store what is known about a data estate, how it changed, and why it is believed?

- DataHub, OpenMetadata and Marquez: their entity models, how they version metadata, how they answer "what did this look like then", and how they identify an asset that was renamed.
- Provenance and confidence: W3C PROV, and any catalog that stores an inferred fact beside a declared one, with its evidence and a person's decision.
- Storage: which of them need a graph database, and what relational designs (valid time, append-only facts) do instead at the size of one person's sources.
- The line between a catalog and DataFoundry: what they all do that rule 12 tells us not to rebuild, and what none of them does.

Not a decision. It recommends what tickets 509 and 510 should borrow.

## Research result (2027-01-01)

The write-up and sources are in [docs/research/501-metadata-graph-prior-art.md](../docs/research/501-metadata-graph-prior-art.md). Nothing was downloaded. Pages were read through a summarising tool, so check a detail before relying on it.

- **The gap:** in the pages read, none of DataHub, OpenMetadata or Marquez keeps an inferred claim, its Evidence and a person's decision as separate linked records. OpenMetadata comes closest, with a tag's state, reason and who applied it, but no confidence.
- **History:** DataHub versions parts of an asset and works out the changes when asked. OpenMetadata numbers its versions. Marquez keeps immutable dataset versions tied to the run that made them.
- **Renames:** DataHub's and OpenLineage's identifiers contain the name, so a rename most likely makes a new asset there too. That is an inference; neither document says so.
- **Storage:** the documents read show relational databases at the core. Append-only rows with two times, when a fact was true and when it was recorded, fit one person's sources.
- **Recommended for 509:** a claim with its kind, origin, confidence and Evidence; the decision as its own record; W3C PROV's words but not its formats; no descriptions, ownership, tags or glossaries.
- **Recommended for 510:** two times for each fact, "what did we know then" as a query, changes worked out and not stored, an asset ID apart from its name, and a rename as a claim that a person judges.
- **Not verified:** what OpenMetadata does to lineage on a rename, what starts a new Marquez version, DataHub's present Neo4j support, and that no catalog page elsewhere describes an inferred marker.
