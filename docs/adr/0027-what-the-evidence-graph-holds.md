# 27. What the Evidence Graph holds

Date: 2027-01-01. Status: accepted by the maintainer on 2027-01-01, in [ticket 509](../../.wayfinder/509-df2-evidence-graph-contents.md). Not built yet. It keeps [ADR 0020](0020-schema-graph-contract.md) as it is.

## Context

The overhaul proposal asks for a central Evidence Graph with twelve kinds of thing, from tables to dashboards, owners and policies. Rule 12 forbids a custom data catalog, and catalogs already hold most of that list. In the pages read for [ticket 501](../../.wayfinder/501-df2-metadata-graph-prior-art.md), none of DataHub, OpenMetadata or Marquez keeps an inferred claim, its Evidence and a person's decision as separate linked records. DataFoundry already does, in its SchemaSnapshots, AnalysisRuns, claims and Verdicts.

## Decision

- **The Evidence Graph is everything DataFoundry knows about one DataSource,** across all its snapshots and runs. It is a way of reading records that exist, not a new store. Whether any history is stored is decided in [ticket 510](../../.wayfinder/510-df2-history-and-identity.md).
- **`SchemaGraph` stays at version 1** as the view of one run that other modules read.
- **Every item says where it came from.** It is declared by the source, measured from it, or a claim with Evidence that a Verdict can judge. Business entities, column meanings and sensitive columns enter only as claims.
- **The boundary:**

| The proposal's kind | Decision |
| --- | --- |
| Data sources; data assets with their columns; relationships, with Keys; evidence; decisions | In |
| Events | DataFoundry's own only: snapshots, runs and Verdicts. Pipeline events stay in Pipeline Autopsy |
| People | Only the name on a Verdict. No owners |
| Pipelines | Out. Phase 3 may import them |
| Contracts | Out. Phase 3 may link to them |
| Applications, consumers such as dashboards and reports, policies | Out |

- **Hand-written descriptions, tags and ownership are refused.**
- **A person cannot add a join in the first version.** A Verdict judges only a claim DataFoundry made. If this is built, the person names the join and DataFoundry checks it against the data, so that it enters with Evidence.
- **Room for imports:** a fact read from another tool's file gets a third origin, `imported`, and names the file or tool. It never counts as declared, because the source did not say it. A view's definition comes from the source, so it is declared.
- **Room for several sources:** every reference to an asset includes its DataSource's ID. A link between two sources can then be added without changing older records.

## Alternatives

- **All twelve kinds.** It would be a data catalog, kept up to date by hand.
- **Replace `SchemaGraph`.** Data Mirage and Intent Compiler read it, and one run's joins are all they need.
- **One graph over every source.** The first workflow has one source, and links between sources are out of Phases 0 to 2.
- **Let a person type in a missing join as a fact.** It would be the one item with no Evidence.

## Consequences

- A join that DataFoundry misses, and did not keep as undecided, cannot be recorded. Relationship recall is 0.80 on development, so this will happen. The first trial asks whether people miss it ([ticket 506](../../.wayfinder/506-df2-user-conversations.md)).
- Each new kind of claim needs its own Evidence, its own rule for a Verdict, and its own evaluation.
- When `imported` is added to `SchemaGraph`'s `origin`, the contract's version goes up. The rule for consumers has to say what an imported item may be used for, since today it treats every origin but `inferred` as declared.
- The name of a column alone does not identify it over time, since the glossary ties a Column to one snapshot. Ticket 510 settles that before a claim about a column can be followed from run to run.
