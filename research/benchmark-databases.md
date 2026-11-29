# Ground-truth benchmark databases (ticket 004)

Question: which freely licensed sample databases have known keys and relationships usable as ground truth for Schema Archaeologist, and how do we load them and strip their declared constraints?

Researched 2026-11-28. Claims are tied to a primary source (URL in brackets). Claims marked **(unverified)** came from a search snippet or memory, not a first-party page.

## Direct answer

Recommended starter set (5), in the order to build them:

1. **Chinook** (MIT). 11 tables, 11 FKs, about 1 MB. Ships natively for both SQLite and PostgreSQL, so it is the smoke test for both loaders. The SQLite build is PascalCase (`ArtistId`); the PostgreSQL build is snake_case (`artist_id`). That gives two naming styles from one schema.
2. **Pagila** (PostgreSQL License). Sakila port, 16 base tables plus `payment` partitions. Clean snake_case, composite PKs (`film_actor`), two FKs from `film` to `language` (`language_id`, `original_language_id`), which tests the "column name does not equal target name" case.
3. **Northwind** via `pthom/northwind_psql` (Ms-PL). 14 tables, 13 FKs, about 350 KB SQL. Small, classic, and a common baseline in FK-detection papers.
4. **AdventureWorks 2014 OLTP** (MIT repo). 68 to 71 tables, about 91 FKs, composite keys, several schemas. This is the hard-case anchor. It is also the only free sample here with a "messy at scale" shape and a published FK-detection baseline.
5. **TPC-H, generated locally and never committed** (TPC EULA forbids redistribution). 8 tables, 8 FKs (one composite). Column prefixes (`l_orderkey` vs `o_orderkey`) defeat naive name matching, so it is a valuable hard case even though it is tiny.

Stretch, not in the starter set: **MusicBrainz** (CC0 core dump, hundreds of tables, large; for scale tests) and **CTU Prague repository** (about 148 databases on a public MariaDB, no stated license; use as a download-on-demand pool, do not vendor).

Skip for now: **TPC-DS** (same EULA problem as TPC-H, 24 tables, about 100+ FKs; add later if TPC-H is useful), **JOB/IMDB** (schema declares no FKs, data license not stated, 3.6 GB; ground truth would have to be hand-labelled), **Stack Exchange dump** (XML, no declared relations, 92 GB total, CC BY-SA attribution rules).

Repo policy this implies: commit **only** the stripping/loading scripts and the extracted ground-truth files (tiny JSON), plus the DDL of MIT/PostgreSQL/Ms-PL-licensed databases if wanted. Download data at test time via a script. Never commit TPC output, IMDB data, or Stack Exchange data.

## Comparison table

| Database | License / redistribute in public repo? | Size | Tables / FKs | Naming | PostgreSQL | SQLite |
|---|---|---|---|---|---|---|
| Chinook v1.4.5 | MIT, yes [1] | `.sqlite` 1.07 MB; PG `.sql` 0.6 MB [2] | 11 / 11 (counted from the release SQL files) | SQLite build PascalCase; PG build snake_case. Clean | Native script `Chinook_PostgreSql.sql` [2] | Native `.sqlite` and `.sql` [2] |
| Pagila (v4.0.0 layout) | PostgreSQL License, yes [3] | schema 90 KB; about 999 customers, 51.8k rentals, 51k payments [3] | 16 base tables plus 55+ `payment_pYYYY_MM` partitions / about 23 FKs on base tables (counted from `pagila-schema.sql`); partitions repeat the 3 payment FKs | Lowercase singular snake_case. Clean | Native; needs PG 18+ and pgvector for the full 4.0 schema [3] | No first-party build; convert from PG |
| Northwind (`pthom/northwind_psql`) | Ms-PL, yes if license text kept [4] | `northwind.sql` 350 KB | 14 / 13 (counted). A paper counts 13 tables / 11 FKs [10] | Lowercase snake_case per the README. Clean | Native `northwind.sql`; Docker compose provided [5] | No first-party build; convert |
| AdventureWorks 2014+ | `microsoft/sql-server-samples` is MIT, "Copyright (c) Microsoft Corporation" [6]. MIT repo license; confirm it covers each release asset before vendoring data | OLTP: CTU copy 233.8 MB, 754k rows [8] | 71 / 91 per a paper [10]; the PG port builds 68 tables in 5 schemas [7] | PascalCase, schema-qualified, composite keys, FK-PK reuse across subtypes. Messy | Community port `lorint/AdventureWorks-for-Postgres` (MIT) builds from Microsoft's CSVs [7] | None first-party |
| TPC-H v3.0.1 | **No.** EULA 2.2 s.4(a)(1) bars copying and distribution beyond the license; modification allowed; results disclosure restricted [11] | SF=1 is about 1 GB; SF in {1,10,30,100,...} [12] | 8 / 8 FK constraints (7 simple + 1 composite `l_partkey,l_suppkey -> partsupp`) per spec cl. 1.4.2.3 [12]; one paper counts 9 [10] | Prefix naming (`c_custkey`, `o_custkey`). Names do not match across tables. Hard | Generate with `dbgen`, load via COPY | Load from `.tbl` files |
| TPC-DS v4.0.0 | **No**, same EULA [11] | scale-factor driven | 24 (7 fact + 17 dimension) [13] / about 106 FKs per one paper **(unverified, 2026 preprint snippet)** [14] | Prefix naming (`ss_`, `cs_`, `d_`). Hard | Generate, load | Generate, load |
| JOB / IMDB | Schema repo has no license statement; data license "see imdb.com/interfaces" [15]. Treat as not redistributable | 3.6 GB CSV (May 2013 snapshot) [16] | 21 tables / FKs **not declared** (21 PKs only) [17]; relationships implied by `<entity>_id` names | Lowercase snake_case, every PK is `id`, FK names like `movie_id`, `person_role_id`, `episode_of_id`. Medium | Native `schema.sql` + CSV [15] | Load CSV |
| MusicBrainz | Core dump CC0; derived, edit, stats, cover-art dumps CC BY-NC-SA 3.0 [18][19] | tens of GB **(unverified: 26.8 GB per HPI IND page snippet [23])** | 382 tables / 354 FKs per one paper [10]; `CreateFKConstraints.sql` has hundreds of FKs named `<table>_fk_<column>` [20] | Snake_case, many `_gid_redirect`, `_alias`, `_type` tables. Large, noisy | Native; official dumps load into PG via MusicBrainz server setup [19] | No |
| Stack Exchange dump | CC BY-SA 4.0 with attribution rules (author names, links) [21] | 92.3 GB total (2024-04-02); one 7z per site [21] | 8 XML files per site (Posts, Users, Votes, Comments, Badges, Tags, PostHistory, PostLinks) [21]; no declared relations. Truth must be hand-derived | `OwnerUserId`, `ParentId`, `PostTypeId` style. Messy, polymorphic | Load XML yourself | Load XML yourself |
| CTU Prague Relational Repository | No license stated on site; citation requested [8][9] | 148 databases [9]; e.g. Financial 8 tables, 78.8 MB [8] | Per-database; keys are preserved in MariaDB, so declared FKs are the truth [9] | Mixed; includes composite keys, loops, messy sets | Dump from MariaDB (convert) | Dump from MariaDB (convert) |

Notes on the table:

- FK counts differ by source because of what counts (composite FK as one or several, junction tables, partitions). A paper lists TPC-H as 9 FKs, Northwind as 11, and AdventureWorks as 91 [10]. The spec says 8 constraints for TPC-H [12]. Our ground-truth file must define a composite FK as one entry with column lists, and record the counting rule.
- I counted Chinook, Pagila and Northwind FKs with a regex on the downloaded SQL. Treat those counts as approximate (+/- 1) until the extraction script from the next section runs against a live database.
- Hosted-DB gotcha: CTU credentials are published on its own pages (host `relational.fel.cvut.cz`, port 3306, public `guest` account) [8]; `relational-data.org` redirects there [9].

## Loading notes

All commands assume local PostgreSQL 16+ and Python 3.11+ with the stdlib `sqlite3`. Downloads go to a gitignored `data/benchmarks/` directory.

**Chinook**
- SQLite: download `Chinook_Sqlite.sqlite` from the v1.4.5 release assets [2]. No load step.
- PostgreSQL: `createdb chinook && psql -d chinook -f Chinook_PostgreSql.sql`. The script creates tables, then adds FKs in a separate "Create Foreign Keys" section [2].

**Pagila**
- `createdb pagila && psql -d pagila -f pagila-schema.sql && psql -d pagila -f pagila-data.sql` (use `pagila-insert-data.sql` instead for INSERT-based data; load only one) [3].
- The 4.0 schema needs PG 18+ and pgvector (`film_embedding`) [3]. If the local server is older, pin an older Pagila tag.
- Partitions: the `payment` parent has about 55 monthly partitions. Ground truth should treat only the parent as a table and skip children (`pg_constraint.conparentid = 0` and `pg_class.relispartition = false`).

**Northwind**
- `createdb northwind && psql -d northwind -f northwind.sql` [5].

**AdventureWorks**
- Microsoft ships `.bak` files (SQL Server only) and an OLTP install-script zip [22]. For PostgreSQL, use `lorint/AdventureWorks-for-Postgres`: download the "Adventure Works 2014 OLTP Script" zip, copy the CSVs next to `install.sql`, run `ruby update_csvs.rb`, then `psql -f install.sql` [7]. Database name is quoted mixed case (`"Adventureworks"`).
- Alternative that needs no SQL Server: copy it from the CTU MariaDB (`AdventureWorks2014`, 71 tables) [8], then convert to PG.
- SQLite: build from the PG copy (see "Cross-engine copies").

**TPC-H**
- Download the toolkit from tpc.org after accepting the EULA. I did not verify the download page. Build `dbgen`, run `dbgen -s 0.01` (small), then `COPY ... DELIMITER '|'`. Strip the trailing `|` from each line first. Do not commit `dbgen`, `.tbl` files, or the toolkit DDL [11].
- DuckDB's `tpch` extension (`CALL dbgen(sf=0.01)`) is a license-friendlier way to produce the data, but I did not check its terms. **(unverified)**

**Cross-engine copies (PostgreSQL to SQLite)**
- No first-party SQLite builds exist for Pagila, Northwind, AdventureWorks or TPC-H. Generic route: load in PG, then copy each table with Python (`psycopg` `COPY ... TO STDOUT` into `sqlite3.executemany`) using column types mapped to SQLite affinities. `pgloader` can also target SQLite sources, but I did not verify the reverse direction. **(unverified)**

## Constraint stripping and ground-truth extraction

Principle: **extract the truth first, strip second, in one script, in one transaction where possible.** Hidden hints also matter. A PK implies a unique index, so remove those too; otherwise an inferrer reading `pg_indexes` or `PRAGMA index_list` sees the answer.

### PostgreSQL

1. Extract PK and FK constraints, including composite ones, from the catalog. Skip partition children.

```sql
SELECT c.contype,                                 -- 'p' or 'f'
       n.nspname AS schema, t.relname AS table,
       (SELECT array_agg(a.attname ORDER BY k.ord)
          FROM unnest(c.conkey) WITH ORDINALITY k(attnum, ord)
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum) AS columns,
       fn.nspname AS ref_schema, ft.relname AS ref_table,
       (SELECT array_agg(a.attname ORDER BY k.ord)
          FROM unnest(c.confkey) WITH ORDINALITY k(attnum, ord)
          JOIN pg_attribute a ON a.attrelid = c.confrelid AND a.attnum = k.attnum) AS ref_columns
FROM pg_constraint c
JOIN pg_class t ON t.oid = c.conrelid
JOIN pg_namespace n ON n.oid = t.relnamespace
LEFT JOIN pg_class ft ON ft.oid = c.confrelid
LEFT JOIN pg_namespace fn ON fn.oid = ft.relnamespace
WHERE c.contype IN ('p', 'f')
  AND c.conparentid = 0
  AND NOT t.relispartition
  AND n.nspname NOT IN ('pg_catalog', 'information_schema');
```

   Write the result to `ground_truth/<db>.json`: `{"database", "engine", "tables": [...], "primary_keys": [{"table", "columns"}], "foreign_keys": [{"table", "columns", "ref_table", "ref_columns"}]}`. Use column lists everywhere so composite keys need no special case. Add a `"counting_rule"` string.
2. Strip. Generate the statements from the catalog, drop FKs first, then PKs (a PK cannot be dropped while an FK depends on it, unless `CASCADE` is used):

```sql
SELECT format('ALTER TABLE %I.%I DROP CONSTRAINT %I', n.nspname, t.relname, c.conname)
FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace
WHERE c.contype IN ('f','p','u') AND c.conparentid = 0 AND NOT t.relispartition
  AND n.nspname NOT IN ('pg_catalog','information_schema')
ORDER BY (c.contype <> 'f');   -- FKs first
```

   Then drop remaining unique and plain indexes (`DROP INDEX`) on the same tables so no key hint remains. Decide per run whether to keep `NOT NULL`. Real undocumented databases usually keep it, so default to keeping it and offer a "full strip" variant.
3. Do the strip on a **copy** (`CREATE DATABASE x_stripped TEMPLATE x`) so the original stays queryable for debugging.

### SQLite

SQLite cannot drop a constraint with `ALTER TABLE`, so rebuild tables.

1. Extract the truth: `PRAGMA table_info(t)` (its `pk` column gives PK order, which handles composite keys) and `PRAGMA foreign_key_list(t)` (rows sharing an `id` form one composite FK; `seq` gives the order; `table` and `to` give the target). Run these per table from `sqlite_master`.
2. Strip with a short Python script: for each table, create `t__new` with the same column names and declared types but no `PRIMARY KEY`, `REFERENCES` or `UNIQUE`; `INSERT INTO t__new SELECT * FROM t`; drop `t`; rename `t__new` to `t`. Drop indexes explicitly. Avoid `PRAGMA writable_schema` surgery: it is documented as risky and can corrupt the file.
3. The stripped table keeps SQLite's implicit `rowid`. `WITHOUT ROWID` needs a PK, so it is not an option; make the inferrer ignore `rowid`.
4. SQLite quirk: `foreign_keys` pragma is off by default, but `PRAGMA foreign_key_list` still reports declared FKs, so extraction works without enabling it.

### What the benchmark harness should record

- Ground-truth file per database (schema above), plus a hash of the stripped DB so a scoring run is reproducible.
- Both directions of a PK-FK pair share one entry; score FKs as (child columns, parent columns) tuples, order-aware for composite keys.
- Unlabelled-but-valid relationships (for example JOB's `movie_id` columns, which have no declared FK) must not count as false positives silently. Keep a separate `"undeclared_but_valid"` list for hand-labelled extras so precision is not unfairly penalised. Papers differ on this choice [14].

## Open items

- Pagila and Chinook data size on disk once loaded (not stated by sources).
- Whether AdventureWorks release assets carry the same MIT terms as the repo license file (I only verified the repo's `license.txt`).
- TPC-H/DS download page terms and whether DuckDB's generator is acceptable for generated-on-demand data.
- Stack Exchange per-table key columns: I could not fetch the schema documentation from meta.stackexchange.com (blocked), so key columns for that dump are not verified.

## Sources

1. Chinook license (MIT, "Copyright (c) 2008-2024 Luis Rocha"): https://raw.githubusercontent.com/lerocha/chinook-database/master/LICENSE.md
2. Chinook v1.4.5 release assets and sizes: https://api.github.com/repos/lerocha/chinook-database/releases/latest ; repo: https://github.com/lerocha/chinook-database
3. Pagila README (license, files, load steps): https://github.com/devrimgunduz/pagila
4. northwind_psql license (Ms-PL): https://raw.githubusercontent.com/pthom/northwind_psql/master/LICENSE
5. northwind_psql README (load steps): https://github.com/pthom/northwind_psql
6. Microsoft SQL Server samples license (MIT): https://raw.githubusercontent.com/microsoft/sql-server-samples/master/license.txt
7. AdventureWorks for PostgreSQL port: https://github.com/lorint/AdventureWorks-for-Postgres
8. CTU dataset pages: https://relational.fel.cvut.cz/dataset/AdventureWorks and https://relational.fel.cvut.cz/dataset/Financial
9. CTU repository home and About; paper arXiv:1511.03086: https://relational.fel.cvut.cz/ ; https://relational.fel.cvut.cz/about ; https://arxiv.org/abs/1511.03086
10. LLM-FK paper, benchmark table (TPC-H, Northwind, TPC-E, AdventureWorks, MusicBrainz): https://arxiv.org/html/2603.07278
11. TPC End User License Agreement 2.2: https://www.tpc.org/TPC_Documents_Current_Versions/txt/EULA_v2.2.0.txt ; documents index: https://www.tpc.org/tpc_documents_current_versions/current_specifications5.asp
12. TPC-H spec 3.0.1 (cl. 1.4, 1.4.2.3, 4.1.3): https://www.tpc.org/tpc_documents_current_versions/pdf/tpc-h_v3.0.1.pdf
13. TPC-DS spec 4.0.0 (cl. 1.3.3, 7 fact + 17 dimension tables): https://www.tpc.org/tpc_documents_current_versions/pdf/tpc-ds_v4.0.0.pdf
14. Scalable Join Inference (TPC-DS 106 FKs, ground-truth choice; preprint, not independently verified): https://arxiv.org/pdf/2603.04176
15. Join Order Benchmark repo (data sources, schema files): https://github.com/gregrahn/join-order-benchmark
16. Leis et al., "How Good Are Query Optimizers, Really?" (21 tables, 3.6 GB CSV, 113 queries): https://www.vldb.org/pvldb/vol9/p204-leis.pdf
17. JOB `schema.sql` (no FK declarations): https://raw.githubusercontent.com/gregrahn/join-order-benchmark/master/schema.sql
18. MusicBrainz database overview and licenses: https://musicbrainz.org/doc/MusicBrainz_Database
19. MusicBrainz download page (dump files, per-file licenses): https://musicbrainz.org/doc/MusicBrainz_Database/Download
20. MusicBrainz `CreateFKConstraints.sql`: https://raw.githubusercontent.com/metabrainz/musicbrainz-server/master/admin/sql/CreateFKConstraints.sql
21. Stack Exchange data dump (Internet Archive): https://archive.org/details/stackexchange
22. AdventureWorks install page (Microsoft Learn): https://learn.microsoft.com/en-us/sql/samples/adventureworks-install-configure
23. HPI Metanome IND page (MusicBrainz size snippet, unverified): https://hpi.de/en/database-group/projects/data-integration-projects/repeatability/data-profiling/metanome-ind-algorithms/
