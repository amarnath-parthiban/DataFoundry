---
id: "500"
title: DataFoundry 2.0 spec
labels: [wayfinder:map]
status: open
---

## Destination

A build-ready spec for the first three phases of DataFoundry 2.0: the product direction (Phase 0), the shared foundation (Phase 1) and discovery of an inherited database as the flagship (Phase 2). Phases 3 to 6 are an outline with the condition that opens each. Coding Phases 1 and 2 can start with nothing left to decide.

## Notes

- Opened on 2027-01-01 from an overhaul proposal the maintainer supplied. The proposal is input, not a decision: where it and a ticket's Resolution differ, the Resolution counts.
- **Decided by the maintainer on 2027-01-01, before charting:**
  1. This map specifies Phases 0 to 2 in full and only outlines the rest.
  2. DataFoundry becomes a tool that a real data engineer uses on an inherited database. Enterprise use is a later goal. This replaces "a portfolio piece first"; [What the project now says it is](519-df2-product-wording.md) settles the wording.
  3. The maintainer will talk to three to five data engineers. That does not block the foundation, but one person trying DataFoundry on a real schema is required before Phase 3.
  4. Budget: 10 to 15 hours a week for 26 weeks, about 260 to 390 hours.
  5. These limits stay: local and single-user, $0 to run, useful without a model, read-only sources, one modular application.
  6. Rule 12 (no custom data catalog) stays. The Evidence Graph holds only what DataFoundry inferred, observed or was told in a Verdict.
- **Facts that shape the questions** (checked at `2212c79`):
  - `SchemaGraph` version 1 (ADR 0020) already carries one run's Keys and Relationships with origin, tier, confidence, Verdict and a link to the Evidence. It covers one source, and is computed, never stored.
  - SchemaSnapshots and AnalysisRuns are immutable and Verdicts are append-only, so much of the history exists already. A renamed asset counts as a new one.
  - Sources today: PostgreSQL, SQLite, MySQL and MariaDB, DuckDB files, and Parquet or CSV folders.
  - Roles label each table by rules. Nothing groups tables into business entities or marks sensitive columns.
  - Lineage exists only in Pipeline Autopsy, from OpenLineage events, and is not tied to DataAssets.
  - Relationship recall is 0.80 on development, under its 0.85 bar. The largest benchmark has about 70 tables.
- Each grilling ticket is the maintainer's decision, one ticket for each session. Use the grilling and domain-modeling skills. Record vocabulary in `GLOSSARY.md` and hard-to-reverse choices in `docs/adr/`.
- Downloads, migrations, opened holdouts, pass bars and releases each need their own yes.

## Order

1. Takeable now: [Talk to three to five data engineers](506-df2-user-conversations.md), [How Phase 2 is evaluated](518-df2-evaluation.md) and the sentence in [What the project now says it is](519-df2-product-wording.md).
2. [Talk to three to five data engineers](506-df2-user-conversations.md) runs beside everything else.
3. [What fits in Phases 0 to 2](507-df2-scope-and-budget.md) made the cut on 2027-01-01. Its build order decides which ticket matters first: state without a server and the wide schema, before the graph.
4. [History: what did we know, and when](510-df2-history-and-identity.md) and [Where the Evidence Graph lives, and how modules use it](511-df2-graph-ownership.md).
5. [Business entities and column meaning](513-df2-entities-and-meaning.md), [Finding sensitive columns](514-df2-sensitive-columns.md) and [Lineage and dependencies in the graph](515-df2-lineage-inputs.md), in any order.
6. [Do long runs need a worker](516-df2-long-runs.md), [How the map of an inherited database looks](517-df2-discovery-map-prototype.md), [How Phase 2 is evaluated](518-df2-evaluation.md) and [What the project now says it is](519-df2-product-wording.md), each when its own blockers close.
7. [The build plan, and the gates for Phases 3 to 6](520-df2-build-plan-and-gates.md) closes the map.

## Decisions so far

Beyond the six above:

- [Prior art for metadata graphs with history and evidence](501-df2-metadata-graph-prior-art.md): no catalog read keeps a claim, its Evidence and a decision apart; append-only relational rows with two times are enough, and no graph database is needed.
- [Prior art for inferring business entities, column meaning and sensitive columns](502-df2-semantic-discovery-prior-art.md): nothing published is shown to work from names and statistics alone on an unseen schema, so start with rules and measure it ourselves.
- [Larger and badly named schemas to evaluate on](503-df2-larger-schemas.md): public schemas of 400 to 1,500 tables exist with declared keys; Evergreen, DHIS2 and OFBiz lead the shortlist.
- [Connector interfaces, and where lineage can be read for free](504-df2-connector-and-lineage-inputs.md): keep the two ports and add capabilities and a check; object storage is the cheapest next source; view definitions are the first lineage input, at table level.
- [The first user and the first workflow](505-df2-first-user-and-workflow.md): a data engineer who must keep an inherited database running, on a copy of it, with no server to set up. They take away a document to send, with each join's certainty and the open questions.
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md): 208 planned hours of the maintainer's time and 100 stretch hours. A plain document reaches one person before the graph and entities are built; view definitions, recall, changes over time and the interactive map are stretch.
- [Keeping state without a server](521-df2-state-without-a-server.md): a SQLite file for Schema Archaeologist when no PostgreSQL is set up, kept immutable by triggers and upgraded by DataFoundry itself ([ADR 0026](../docs/adr/0026-local-app-state-in-a-sqlite-file.md)).
- [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md): one graph for each DataSource, read from records that exist, where every item is declared, measured or a claim with Evidence. Owners, dashboards, policies and descriptions stay out ([ADR 0027](../docs/adr/0027-what-the-evidence-graph-holds.md)).
- [Measure a schema of 300 tables](522-df2-measure-a-wide-schema.md): 300 ordinary made-up tables take 7.1 minutes and 2.4 GB in one process. Memory breaks first, while candidates are made, when many columns are unique by accident.
- [How the map of an inherited database looks](517-df2-discovery-map-prototype.md): the document is a lookup page that opens on a short overview, with one list of open questions, reasons in plain words and no pictures at first.
- [What happens to the four other modules, and to the unreleased work](508-df2-existing-modules-meanwhile.md): fixes only for the other four modules; Data Mirage is released now, ContractBreaker once its holdout has a yes, and Schema Archaeologist's model with 2.0.
- [History: what did we know, and when](510-df2-history-and-identity.md): history is computed from stored records, and a rename is a claim that a person accepts ([ADR 0028](../docs/adr/0028-who-owns-the-evidence-graph-and-its-history.md)).
- [Where the Evidence Graph lives, and how modules use it](511-df2-graph-ownership.md): Schema Archaeologist owns the Evidence Graph and other modules only read it (ADR 0028).
- [Business entities and column meaning](513-df2-entities-and-meaning.md): entities before column meaning, by rules only, after the first trial.
- [Finding sensitive columns](514-df2-sensitive-columns.md): a few classes, from names only, which inform and never block.
- [Lineage and dependencies in the graph](515-df2-lineage-inputs.md): view definitions only, at table level.
- [Do long runs need a worker](516-df2-long-runs.md): no worker and no checkpoint: one process with progress and a safe stop.

## Later phases

An outline only. [The build plan, and the gates for Phases 3 to 6](520-df2-build-plan-and-gates.md) settles each condition.

| Phase | What it is for | Opens when |
| --- | --- | --- |
| 3. Useful to a team | Data contracts, quality checks, impact of a change, Pipeline Autopsy on real incidents | Phase 2 is released with its results, and one person has used it on a real schema |
| 4. Open to other tools | Read access for AI agents (MCP), a Python SDK, CI use, and the next step for Intent Compiler, ContractBreaker and Data Mirage's privacy | A user asks to reach DataFoundry from another tool, or a module's gap blocks a workflow someone uses |
| 5. Shared installation | Sign-in, permissions, audit, self-hosting | A named person needs to share one installation ([Several users, sign-in and deployment](021-several-users.md)). It starts with a new map and a new threat model |
| 6. Ecosystem | Outside plugins, templates, partner integrations | People outside the project maintain or ask for extensions |

## Not yet specified

- How changes over time are shown to a person, once the history rule is known. A stretch item.
- Better Relationship recall on uninformative names. Whether entity or meaning claims help it is unknown until both exist. A stretch item. [How Phase 2 is evaluated](518-df2-evaluation.md) has a lead: Keys that come out too wide hide the joins into their table.
- How a proposed data contract would follow from accepted claims. It belongs to Phase 3, but the graph should not make it hard.
- What a second run on a changed source should skip, now that a wide schema has been measured ([Measure a schema of 300 tables](522-df2-measure-a-wide-schema.md)).

## Out of scope

- [The connector contract and the first new connectors](512-df2-connector-contract.md), and links between two sources: the first workflow needs neither. They return when a person's source cannot be read, or spans two databases.
- Sign-in, roles, tenants, SSO and SCIM, Kubernetes, a managed cloud, compliance programmes and a marketplace. The limits above rule them out for this map.
- Paid warehouses (Snowflake, BigQuery, Redshift, Databricks), until a user has one.
- Automatic changes to production, and any write to a source.
- Pricing, commercial editions and licensing. The project stays MIT.
- A general chatbot, more modules, and a move to microservices. The proposal rules these out too.

## Where each part of the proposal went

| Proposal | Here |
| --- | --- |
| 1. Vision and positioning | [The first user and the first workflow](505-df2-first-user-and-workflow.md), [What the project now says it is](519-df2-product-wording.md) |
| 2. Evidence Graph | [Prior art for metadata graphs with history and evidence](501-df2-metadata-graph-prior-art.md), [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md), [History: what did we know, and when](510-df2-history-and-identity.md), [Where the Evidence Graph lives, and how modules use it](511-df2-graph-ownership.md) |
| 3.1 Discovery engine | [Prior art for inferring business entities, column meaning and sensitive columns](502-df2-semantic-discovery-prior-art.md), [Business entities and column meaning](513-df2-entities-and-meaning.md), [Finding sensitive columns](514-df2-sensitive-columns.md), [Lineage and dependencies in the graph](515-df2-lineage-inputs.md) |
| 3.2 to 3.5 The other four modules | [What happens to the four other modules, and to the unreleased work](508-df2-existing-modules-meanwhile.md) now; Phases 3 and 4 |
| 4.1 Connectors | [Connector interfaces, and where lineage can be read for free](504-df2-connector-and-lineage-inputs.md); the contract itself is [out of scope](512-df2-connector-contract.md) for now |
| 4.2, 4.3 Deployment, identity and security | Phase 5 |
| 4.4 Data contracts and quality | Phase 3 |
| 4.5 Semantic layer | [Business entities and column meaning](513-df2-entities-and-meaning.md) for entities and meaning; metrics and approved definitions in Phase 4 |
| 4.6 SDK, MCP and CI | Phase 4 |
| 4.7 Performance | [Do long runs need a worker](516-df2-long-runs.md); the rest waits for measurements |
| 5. Workflows | A is Phase 2. B and C are Phase 3. D is Phase 4 |
| 6. Roadmap | This map |
| 7. Measurement | [Larger and badly named schemas to evaluate on](503-df2-larger-schemas.md), [How Phase 2 is evaluated](518-df2-evaluation.md) |
| 8. Business | Out of scope, apart from [Talk to three to five data engineers](506-df2-user-conversations.md) |
| 9. What not to do | Kept, in Out of scope |
