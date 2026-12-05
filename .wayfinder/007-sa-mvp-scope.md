---
id: "007"
title: Schema Archaeologist MVP scope
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["003"]
---

## Question

Which inferences does the MVP make (keys, foreign keys, entity types, suspicious structures)? What is the confidence-scoring method? How does it differ from prior art?

## Resolution

Grilled 2026-11-28. Input: [Prior art for relationship inference](003-fk-inference-prior-art.md).

- **Inferences:** the MVP infers Keys, Relationships and Findings only. Labelling a data asset's role (lookup, junction, fact) is out of scope for this map: the benchmark has no ground truth for it. (Amended 2026-12-05 by [ticket 016](016-sa-asset-roles.md): roles are labelled by rules, with ground truth for each benchmark.)
- **Width:** inferred Keys have at most 3 columns. Inferred Relationships are single-column, plus composite ones only where the referenced Key (declared or inferred) is composite. The width cap is configuration recorded on the AnalysisRun.
- **Approximate inclusion:** a candidate Relationship needs a containment ratio of at least 0.9 (configurable) (amended by [ADR 0005](../docs/adr/0005-inference-beyond-minimal-keys-and-literal-names.md), accepted by the maintainer 2026-11-30: a candidate with a single missing value also holds, at a ratio of at least 0.5; the containment-only baseline keeps the plain 0.9). The ratio is a scoring feature. When it is below 1.0, the missing values raise an orphaned-values Finding.
- **Confidence scoring:** logistic regression over named features, with Platt-style probability output. Candidate features include containment, name similarity, distribution score, value-length difference, table-size ratio, cardinality and data-type match.
  - Trained and scored leave-one-database-out, so no database is scored by a model trained on it.
  - Each feature's contribution to the logit is recorded as Evidence.
  - Keys get a separate model of the same form.
  - Model coefficients are versioned together with the algorithm version on the AnalysisRun.
  - Stack addition: scikit-learn (or a small hand-written logistic regression).
- **Joint selection:** keys and relationships are chosen together, HoPF-style. An inferred Relationship must reference a Key, and each dependent column set references at most one Key. Losing candidates are not stored as Relationships. Each loser is recorded as Evidence on the winner: the rival, its confidence, and the feature it lost on.
- **Declared constraints:** inference runs blind to declared keys and relationships, then reconciles with them. An inferred claim that matches a declared one is kept and marked as matching. A declared Key or Relationship that the data contradicts raises a Finding.
- **Finding kinds (MVP):**
  - Orphaned values under a declared or inferred Relationship.
  - A declared Key or Relationship that the data violates.
  - A data asset with no Key, declared or inferred.
  - PK-to-PK, transitive and self-referencing Relationships are handled in scoring and selection, not reported as Findings.
  - Amendment, 2026-12-05 (issue #39), after the MVP: dead columns and four more kinds, each with Evidence of counts and shares only, never a source value, and each scored against an injected fault in the dirty variants:
    - **Suspicious declared link:** a declared Relationship with under half its distinct values contained, columns of different type families, or a referenced side that repeats a non-null value.
    - **Duplicated attribute:** a child column that equals a parent column on every joined row (at least 20) of a selected Relationship. Candidate pairs have the same type family, hold two values, and lie outside every Key and Relationship column.
    - **History gap or overlap:** a table with a start and an end date column (names that differ only by the start or end word) and a repeating entity column, where an interval starts before its entity's latest earlier end, or more than a day after it.
    - **Denormalized columns:** non-key columns that a repeating determinant fixes in all but 1% of rows (the g3 error), checked in DuckDB. The dependent has fewer distinct values than the determinant. One Finding per determinant, listing the columns it fixes.
- **Name features:** string similarity only: tokenised, rare-token-weighted, with abbreviation and plural handling. sentence-transformers is not added. The evaluation ablation may test embeddings later as an experiment.
- **LLM:** none in the MVP, so no Ollama. LLM narration of Evidence is out of scope for this map.
- **Scale:** full scans in DuckDB, cheapest rejects first: type compatibility, then range and distinct-count checks, then the containment query. Sized for the benchmark databases, up to TPC-H SF1. Sampling is deferred.
- **Difference from prior art:** a local, SQL-native, open HoPF-style pipeline. Every Key and Relationship carries per-feature Evidence and its rejected rivals. Approximate inclusion makes it tolerate dirty data. Its confidence is calibrated and measured on a reproducible benchmark.
