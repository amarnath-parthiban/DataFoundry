# 20. Other modules read joins through SchemaGraph, a versioned contract

Date: 2026-12-23. Status: accepted. The maintainer approved it on 2026-12-23. It carries out contract C1 of the [target architecture](../project-reinvention/05_TARGET_ARCHITECTURE_AND_INTEGRATION_CONTRACTS.md) (roadmap item S1.3, finding F-04).

## Context

A reviewed Relationship is Schema Archaeologist's main result, but each module that wants one has to work it out again. Data Mirage merged the snapshot's declarations, the run's claims and the Verdicts in its own code, with its own rule for which to use. Intent Compiler reads Keys and never Relationships, so it cannot offer a known join (F-04). A second copy of that rule could disagree with the first.

## Decision

- **The contract:** `SchemaGraph`, version 1, holds the assets, Keys and Relationships of one AnalysisRun. Each Key or Relationship says where it comes from (`origin`), whether the run selected it (`tier`), what a person decided (`decision`), its confidence, and the claim that holds its Evidence (`claim_id`).
- **The rule for consumers:** an item may be used when it is accepted, or declared, or selected and not rejected. The rule is code, the `use` property of each item, which gives the reason or `None`. It is not a stored field. An undecided item is refused until a person accepts it.
- **Computed, never stored:** `schema_archaeologist.api.schema_graph` builds it from append-only data each time it is read, with the Verdicts that count at that moment. A consumer records the run's ID and the time, as Data Mirage's dataset record already does.
- **Versioning:** adding an optional field keeps the number. Removing or renaming a field, or changing what one means, raises it. A reader ignores fields it does not know and refuses a version it does not know. From version 2 on, it also accepts the version before its own. `tests/fixtures/schema_graph_v1.json` is a stored example that a test loads; each later version adds its own file.
- **Placement:** the models live in Schema Archaeologist and are exported by its `api`. CLAUDE.md promotes code into `packages/` when two modules need it, and today only Data Mirage reads the graph. A consumer imports `schema_archaeologist.api` in any case, to get the graph.

## What version 1 leaves out or leaves null

- **`tier`, `confidence` and `claim_id` are null for a declaration the run did not claim.** There is no claim to describe and no Evidence to link to. They are null together, and only then.
- **`code_commit` is null** for a run stored before its commit was kept, or made outside a Git checkout (roadmap item S0.2).
- **`tier` is never `undecided` for a run stored before undecided claims were kept** ([ADR 0021](0021-undecided-claims-are-stored-beside-the-selected-ones.md), roadmap item S1.1).
- **`coverage` counts the checks of composite Keys and Relationships only.** The run's other checks look for Findings and say nothing about joins. It is null for a run stored before checks were counted.
- **`cardinality` and `ordered_pairs`, the two optional fields of C1, are not there yet.** Nothing computes them. The item that needs one adds it with its producer, and the version stays 1.

## Consequences

- One rule decides which joins other modules use. Data Mirage no longer reads claims or Verdicts itself, and Intent Compiler can use the same graph (roadmap item S3.1).
- `generate` says which kinds it used in its log line and in the event `generation.graph_read`. The dataset record does not say it, because that would change the output for a fixed seed.
- A reject on a declared Key or Relationship is shown as `rejected`, also in later runs, but consumers still use it: the source declares it.
- A graph read later can differ from the one a dataset was made with, if a Verdict was recorded in between. The dataset's run ID and time are enough to work out the earlier one, but no command does that yet.
- A composite Relationship is one item, even when the source declares its columns in another order than the run claims them. Data Mirage used to list such a link twice, and its copy declared the foreign key twice. The item keeps the order that Data Mirage generated from, so the rows are the same and the copy declares the key once.
- The target architecture proposes `packages/contracts` once Data Mirage and Intent Compiler both read the graph. Whether to move the models then is left to that change.
