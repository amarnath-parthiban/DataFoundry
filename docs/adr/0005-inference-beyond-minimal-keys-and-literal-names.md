# 5. Inference beyond minimal Keys and literal names

Date: 2026-11-30. Status: accepted.

## Context

Release 0.1.0 missed three of the seven pass-bar checks: Relationship recall 0.62, Key recall 0.75, and TPC-H's Relationship F1 of 0.00. Its misses were classified before anything changed. They came from a few causes:

- **Names compared literally.** TPC-H prefixes each column with its table (`o_custkey`, `c_custkey`). PostgreSQL's AdventureWorks runs words together (`billtoaddressid`). And a column often names the table it references rather than that table's Key column (`vendorid` references `vendor (businessentityid)`).
- **Subtype hierarchies.** Every subtype in AdventureWorks is keyed by the same `businessentityid`, so a reference to `employee` looked exactly as good as one to `person` or `businessentity`.
- **Composite Keys.** The composite search skipped every table with a unique column, and AdventureWorks gives almost every table a unique `rowguid`. Declared composite Keys are also often wider than the data needs: `film_category (film_id, category_id)` stays the Key when every film has one category.
- **Dirt.** `range_fit` was 0 or 1, so a single orphan past the referenced maximum cost a true link its whole contribution. And in a column of a few values, one orphan took containment below 0.9, so the candidate never reached scoring.

The rule for this work (docs/EVALUATION_STRATEGY.md) is that a fix needs a reason that generalizes, measured with leave-one-database-out and the ablation, and is never tuned to the five benchmarks' numbers.

## Decision

Candidates:

- The composite Key search covers every table and still skips supersets of known Keys.
- Each table's leading two or three columns become a candidate Key when they hold a known Key without being one. They need no uniqueness check. They are generated with the other Keys, before Relationship candidates, so a Relationship can reference one. This amends the first version of this ADR, which added them after containment; issue #40 changed it on 2026-12-03.
- Joint selection treats nested Keys as exclusive: of a Key and its superset, only the more confident is kept.
- A Relationship candidate's containment holds at 0.9 (`min_containment`) or with a single missing value among at least two values. Profile pruning keeps whatever could hold. This amends ticket 007's plain 0.9 rule; the maintainer accepted it on 2026-11-30. The containment-only baseline keeps 0.9.

Features:

- **Name evidence.** Columns are compared with and without the prefix that every column of their table shares (`table_prefix`). A run-together token is split where it ends with another word of the source, or where it starts with an entity, a word of a table's name. Other leading words may be abbreviations (`cust`) and are not split off.
- **`names_referenced_table`.** How much of the referenced table's name the dependent columns spell out, credited only when that table is `most_specific`.
- **`most_specific`.** Whether any other candidate for the same columns references a smaller table that holds at least as many of their values, under a name at least as similar. One-to-one peers do not count.
- **Key features.** `leading` (the Key is the table's first columns) and `redundant` (wider than the data needs, and not explained as an association table's Key). `association` and `inside_association` relate a Key to the table's leading run of non-null columns that each look like a reference. `integer_type` is now the share of integer columns.
- **`range_fit`** is the share of a numeric dependent range that lies inside the referenced range.

Training:

- Each fit chooses its regularization strength by leave-one-database-out log loss over its own training databases, each database weighted the same. A held-out database never informs the choice for its own fold.

## Rejected

Each of these was measured the same way and left out:

- **Training on other databases' dirty variants.** Kept honest, it added nothing once `range_fit` was soft.
- **Pairwise feature interactions.** They made no gain in recall, and they cost the one-contribution-per-feature Evidence.
- **Splitting a token wherever it starts with any known word.** It scored higher on AdventureWorks by cutting `address` into `addr`, `ess`, and it scored worse averaged over the five databases.
- **A `<table>_id` spelling, and `names_referenced_table` net of what the referenced column already says.** Both lowered recall.

## Consequences

- The run-time model must cover the new features. So the prior moves to `sa-prior-0.2.0.dev0.json`, and models trained before 0.2.0 no longer load for scoring.
- Composite search on every table costs more Key checks, and finds more composite candidates to probe. At TPC-H SF1 the probe's cache of distinct value sets grew past 16 GB, so a composite set is no longer cached. A dependent one is made for one candidate and dropped, and a referenced one is read in place. docs/EVALUATION_STRATEGY.md gives the SF1 timings.
- Some misses need conventions that no other benchmark shows, so leave-one-database-out cannot learn them. Two remain on AdventureWorks: one-to-one peers in the `businessentityid` hierarchy, and `(entity, date)` history Keys. They are left to more benchmarks, not to rules written for one database.
