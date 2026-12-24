---
id: "016"
title: Schema Archaeologist asset roles
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["007", "008"]
---

## Question

Should Schema Archaeologist label each data asset's role (lookup, junction, fact, history, entity), and how are roles labelled, scored, stored and handed to Data Mirage (issue #38)? [Schema Archaeologist MVP scope](007-sa-mvp-scope.md) left roles out because the benchmarks had no ground truth for them; [Data Mirage MVP scope](101-dm-mvp-scope.md) deferred a scale factor until a rule tells lookup tables from fact tables.

## Resolution

Decided by the maintainer on 2026-12-05. Inputs: [Shared domain model](005-domain-model.md), [Schema Archaeologist MVP scope](007-sa-mvp-scope.md), [Schema Archaeologist evaluation](008-sa-evaluation.md), [Which model the demo analyzes Pagila with](011-demo-model-leakage.md), [Data Mirage MVP scope](101-dm-mvp-scope.md).

- **Role set (final):** lookup, junction (association), fact (transaction), history (versioned) and entity. Each table carries exactly one role. **Role** is in [GLOSSARY.md](../GLOSSARY.md).
- **Ground truth:** each benchmark has `evaluation/benchmarks/<name>/roles.json`, one label per table with a one-line justification, like the undeclared-but-valid lists. Labels come from declared structure and the databases' documentation, never from the model's output. The implementing agent wrote them; the maintainer spot-checks them later. The sealed holdout has none, since it is never examined. Labelling principles:
  - A junction's Key is the references to the tables it pairs, and its other columns describe the pairing (TPC-H `partsupp`, AdventureWorks `productinventory`), even when another table references it.
  - A table whose rows are lines of a transaction is a fact, even when its Key is two references (`order_details`).
  - A history table's rows are versions of one attribute of another table over time, usually keyed by the reference and a date. A table named "history" whose rows are events is a fact (`transactionhistory`).
  - Geographic and code lists that rows are classified by are lookups (countries, regions, territories, states, cities). User content and business parties are entities, however few rows or columns they have (Chinook `Playlist`, Pagila `store`).
  - A dependent record of an entity that is not a pairing, event or version is an entity (`emailaddress`, `personphone`, `password`).
- **Inference:** rules, run after Findings in a `label roles` phase, over features of the run's own selected Keys and Relationships, row counts and column types, so they stay blind to declarations like the rest of inference. The features are the main Key's width, the share of its columns that reference another table and how many tables they reference, a date column in the Key, out-degree and in-degree (self-references left out), whether the table has more rows than every table it references, log10 of its share of the largest table's rows, its column count, its numeric columns outside the Key that reference nothing (measures), and its date columns that are not audit timestamps (`last_update`, `ModifiedDate`). The rules, in order:
  1. History: the Key is two or more columns, one of them a date. (Until #38's second slice, the Key also had to hold a found reference; see the end of this ticket.)
  2. Junction: the Key is two or more columns, all references, to at least two tables.
  3. Lookup: at most 5 columns, at most 1% of the largest table's rows, and nothing larger referenced.
  4. Fact: more rows than every referenced table, and a date that is not an audit timestamp.
  5. Then, until nothing changes: a table no rule named that references a fact is a fact (its lines), and so is a junction with measures that references a fact.
  6. Otherwise, entity.
- **Confidence:** 1 when a rule names the role and 0.5 for the entity default. It is not calibrated, and the run page says so.
- **Rules, not a classifier:** the evaluation also fits a multinomial logistic regression on the same features, leave-one-database-out. The training databases' features come from Keys and Relationships selected by the held-out fold's scoring model, which never saw the held-out database, so nothing leaks (ticket 011). On the three benchmarks that could run on 2026-12-05 (below), the classifier labelled 19 of 33 tables right and the rules 28, so `analyze` ships rules only and no role model artifact. That comparison is not even: the rules and their thresholds were written with these benchmarks and their labels in view, so 28 is an in-sample score, while 19 is out-of-sample. Revisit when the full five-database run shows the classifier ahead.
- **Unbiased check:** the next holdout sealed (ticket 015) gets role labels written from its own documentation (schema scripts, data dictionary) when it is sealed, never from its values, and the rules are frozen before its first scored run. The rules' score there is their first out-of-sample number. MusicBrainz, sealed before this ticket, has no role labels, to keep its table names out of development.
- **Baseline:** name-only rules with generic naming words, not words taken from the benchmarks' table names: "history" in the name, then two other tables' names in it (junction), then a transaction word (fact), then a code-list word (lookup), otherwise entity.
- **Scoring:** per role, precision and recall over the labelled tables, per database and pooled, for the rules, the classifier and the name-only baseline, in `evaluation.json` and `evaluation.html`, with every table the rules got wrong. A table given another role is a false positive for that role and a false negative for its own. Roles have no pass bar yet. The Key and Relationship scoring model, features and results are unchanged.
- **Claim kind:** `InferredRole` (kind `role`), with subject `role:<role>:<asset>`, a confidence, a message naming the rule that fired, and Evidence holding the role features and the row count: statistics only, never source values. `matches_declared` is always empty, since no source declares a role. Verdicts work on roles like on any claim; export ignores them.
- **Storage:** the `claim` table already stores any claim kind, its subject as JSONB, so no column changes. Migration `0005` adds a check that `claim.kind` is one of key, relationship, finding or role. It is written and tested; the maintainer applies it when asked.
- **Interface:** `run.completed` gains `role_count`. `run.json` carries the role claims, and `run.html` lists them with their features and shows each table's role in the graph. `schema_archaeologist.api` exports `InferredRole`, `AssetRole` and `get_roles(adapters, run_id)`, a table-to-role map that Data Mirage can read (issue #57 will use it for a scale factor).
- **Known limits:** roles inherit Key and Relationship misses: a table with no inferred Key cannot be a junction or a history table, and an empty table looks like a lookup. The thresholds were set from the definitions above with the benchmarks in view.
- **Numbers on 2026-12-05:** PostgreSQL was not reachable, so only Chinook and TPC-H (SQLite) and Northwind (its cached SQLite copy) ran, leave-one-database-out among the three. Pooled over 33 tables: rules 28 right (lookup P 0.80 R 0.80, junction P 1.00 R 0.50, fact P 1.00 R 1.00, entity P 0.80 R 0.92); classifier 19; name-only baseline 23. History has no table in these three; AdventureWorks has all seven. The full run is `uv run datafoundry eval --engine postgresql` (see `docs/EVALUATION_STRATEGY.md`).

## Maintainer review (2026-12-06)

- **The 116 labels are accepted as written**, judgement calls included: `partsupp`, `productinventory` and `billofmaterials` as junctions; `order_details` and `transactionhistory` as facts; `currencyrate` as history; `salestaxrate` and `shipmethod` as lookups; `Playlist` and `store` as entities; `city` as a lookup; `emailaddress`, `personphone` and `password` as entities.
- **The unbiased check stands:** the next holdout sealed gets role labels from its own documentation when it is sealed, and the rules are frozen before its first scored run.
- **The full five-database run** (pooled results on #38) shows the rules never label a table as history: 0 of 7. That is the next slice of #38.

## History, #38's second slice (2026-12-11)

- **Why 0 of 7:** of AdventureWorks' seven history tables, the shipped model selects an `(entity, date)` Key for four. Two of those (`employeepayhistory`, `salespersonquotahistory`) key on `businessentityid`, whose Relationship to the entity is missed, so the old rule (a reference and a date) labelled them lookups. The other three have no Key with a date: `employeedepartmenthistory` has no Key, `salesterritoryhistory`'s Key is `(businessentityid, territoryid)`, and `currencyrate` has a surrogate Key.
- **Change:** rule 1 now needs only a date beside another column in the Key. The column beside it need not be a found reference. With the shipped model, `analyze` labels 4 of the 7 as history, up from 2, and no other table on the five benchmarks gets the role.
- **The evaluation is unchanged:** leave-one-database-out on PostgreSQL still gives history 0 of 7, and every other role the same counts as on 2026-12-06. A fold model that never saw AdventureWorks scores its `(entity, date)` Keys at 0.27 to 0.32 and selects none of them (`docs/EVALUATION_STRATEGY.md`, Key misses). Roles inherit Key misses, as the known limits say. A better history score out of sample needs those Keys first. No other benchmark has them, so a rule for them would be fitted to one database.
- **Not done:** a history signal from a start and end date pair (the `(entity, start, end)` shape #39's history Finding reads). On AdventureWorks it would also fire on `workorderrouting`, a fact, and telling them apart would fit two tables.

- **Answered by the maintainer on 2026-12-11 (issue #38):** the maintainer spot-checks only the judgement calls above, not all 116 labels; with that, #38 closes. A better out-of-sample history score is not part of #38: a new issue adds history tables outside AdventureWorks, from the MySQL `employees` sample (`salaries` and `titles` keyed by `(emp_no, from_date)`), downloaded only with the maintainer's OK. A sixth benchmark changes every leave-one-database-out fold, so the model is retrained and released.

## History tables outside AdventureWorks (issue #214, 2026-12-24)

- **Added:** MySQL's `employees` sample as the sixth benchmark, downloaded with the maintainer's OK. Its labels were written from its declared structure before anything was scored: `departments` lookup, `employees` entity, `dept_emp` and `dept_manager` junctions (their Key is the pair, and their dates describe it), `salaries` and `titles` history. The maintainer has not reviewed them.
- **Result:** history goes from 0 of 7 to 4 of 7 on AdventureWorks, held out, and 4 of 9 pooled. No other role's F1 falls on the tables both runs share. Pooled over all six databases, fact falls from 0.783 to 0.766, from `employees`' own misses. The numbers are in `docs/EVALUATION_STRATEGY.md`.
- **Corrects above:** `titles` is declared with the Key `(emp_no, title, from_date)`, not `(emp_no, from_date)`.
- **Not done:** the release that ships the retrained model, and with it the MusicBrainz holdout (ticket 015).
