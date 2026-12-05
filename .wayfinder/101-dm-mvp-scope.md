---
id: "101"
title: Data Mirage MVP scope and generators
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: []
---

## Question

What does the Data Mirage MVP generate, and how? The brief asks for relational generation across three tables, inferred column distributions and Relationships, and a larger synthetic version of a small dataset. Decide:

- Single-table or relational. If relational: which assets (all tables of a source, or a chosen subset), the generation order, and what happens to cycles and self-references (`employee.reports_to`).
- The generator per table: independent per-column marginals, a joint model that keeps correlations (for example a Gaussian copula over the marginals), or something else.
- How many child rows each parent gets (the cardinality of each Relationship).
- Which column types are supported (numeric, boolean, date and time, low- and high-cardinality text, binary), and what happens to the rest.
- Scale: the source's row counts, or a scale factor.
- Determinism: does the same input, seed and version give identical output?
- New dependencies, if any. Each needs the user's OK before it is installed.

## Resolution

Grilled 2026-11-30.

- **Relational:** every base table of a source (views skipped), parents before children along the Relationships. Foreign-key values come from the generated parents' keys.
- **Generator:** a Gaussian copula per table over empirical marginals (numpy and scipy, already locked). An independent-marginals generator is built in as the baseline.
- **Column types:** numeric, boolean and date or time columns are modelled. Text with at most 50 distinct values is categorical, sampled from the source's labels. Other text becomes random strings within the source's length range, never copied. Unsupported types (bytea, arrays, tsvector, JSON) are generated as null, their NOT NULL is dropped, and the report lists them as not generated. *Amended 2026-12-03 (issue #54):* a PostgreSQL domain is reflected as its base type; bytea becomes random bytes within the source's length range, never copied; every column still not generated carries its reason in the record and on the report. *Amended 2026-12-03 ([issue #61](https://github.com/amarnath-parthiban/DataFoundry/issues/61)):* other text gets a Text class from pattern shares over its fitted values, recorded with that Evidence, and built-in values of that class: emails and URLs on example.com, person names from built-in lists, phones and postal codes in a shape at least 5 fitted values share with fresh digits and letters, and placeholder Latin within the source's length range for free text; still never copied.
- **Keys:** fresh surrogate values (sequential integers, random UUIDs, unique random strings of the source's length). Source key values never appear in the output.
- **Unique columns:** *Added 2026-12-05 ([issue #53](https://github.com/amarnath-parthiban/DataFoundry/issues/53)), decided by the maintainer:* a modelled column whose non-null source values all differ, over at least 2 of them, is generated as unique even with no Key on it. Distinctness is read on every source row, held-out rows included, as Schema Archaeologist's profile reads it. The column is a sample without replacement from its fitted marginal, the same interpolated distribution every modelled column is read at, not a permutation of the source values: a row keeps its draw unless an earlier row holds the value, and each repeat is drawn again from the marginal, skipping values already used. Nulls stay where the draw puts them. When the marginal has fewer unused values than rows to fill (an integer or date range narrower than the rows, or labels lost to the holdout), generation goes on: after at most 16 draws a row, the rows left keep their repeats, and the record shows the column as not kept unique. Random text, bytes and UUIDs have no marginal and are not covered; neither is the optional SDV generator, which draws its own rows. Fidelity reports which of these columns the copy keeps unique, and the share ([ticket 103](103-dm-fidelity-metrics.md)).
  - *Why 2 rows.* Source-unique modelled columns under no Key, with the benchmarks' declared Keys and Relationships as the blueprint (as `dataset eval` uses), by minimum non-null rows: at 2 or 3, 13 columns (Chinook 1, TPC-H 1, Northwind 1, Pagila 0, AdventureWorks 10, not counting two text columns of digits that become random text); at 5, 11; at 10, 5; at 20, 2. Pagila and AdventureWorks were read from their dump files with guessed types, since no PostgreSQL server was at hand. In Pagila's round-trip run the blueprint is inferred, and three of its four such columns have 2 rows (`store.manager_staff_id`, `store.address_id`, `staff.address_id`), so any higher minimum keeps the gained Relationship. Before the change, the columns that came out with repeats over seeds 0 to 2 had 2 to 4 rows (`store.manager_staff_id`, AdventureWorks' `shoppingcartitem.quantity` on every seed and `specialoffer.maxqty`), apart from AdventureWorks' `businessentity.modifieddate` over 20,777 rows on one seed: a higher minimum would exempt exactly the columns that need the rule. After it, every one of them stays unique, median column fidelity and every privacy figure are unchanged on all five benchmarks, median pair fidelity moves only on AdventureWorks' seed 2 (0.9846 to 0.9849), and the Pagila round trip, on a SQLite copy of the dump, keeps 18 of 18 Relationships and gains none on seeds 0 to 2.
- **Cycles:** every table's surrogate keys are generated first, then all foreign keys are filled in a second pass, so self-references and cycles of any nullability work. Amended 2026-11-30: the first answer (a cycle of NOT NULL foreign keys fails) would have failed on Pagila's `store` and `staff`, and row counts are fixed to the source's, so no cycle needs an error. Amended 2026-12-04 (issue #56): the one exception is a ring of key columns that are each a foreign key to the next, so no column in it has fresh values to start from. Generation refuses it and names its Relationships, even when a column in the ring is nullable: breaking it there keeps a two-table ring consistent but leaves orphans in longer rings.
- **Children per parent:** sampled from the source's children-per-parent distribution, including childless parents and the foreign key's null rate. With several parents, the first Relationship in key order sets the row count; the other foreign keys are sampled uniformly from their parent's generated keys. Joint conditioning on several parents is deferred. Amended 2026-12-03 (issue #56): every other foreign key also gets its source's children-per-parent counts, shuffled over the rows. Inside a grouped primary Key with one other parent (a junction table), each group draws its other parents without replacement, weighted by the children each still has to get. With two or more such parents the draw stays uniform. The foreign keys are still drawn independently of each other.
- **Scale:** the source's row counts only. A scale factor is deferred; it needs a rule that tells lookup tables from fact tables.
- **Determinism:** the same source data, structure, config, seed and Data Mirage version give identical output (numpy PCG64, recorded seed, source rows read in key order).
- **Dependencies:** none new.
