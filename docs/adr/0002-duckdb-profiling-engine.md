# DuckDB attaches source databases for profiling and inference

Schema Archaeologist reads a source's structure through SQLAlchemy reflection, but runs profiling and inclusion-dependency queries in DuckDB, which attaches PostgreSQL and SQLite sources through its `postgres` and `sqlite` extensions. This gives one SQL dialect for every source type and fast cross-table joins, instead of hand-writing SQL per dialect or pulling whole tables into pandas or Polars.

## Considered Options

- Hand-written SQL per dialect, run inside each source: pushes work to the source, but doubles the query code for every new source type.
- Pulling data into pandas or Polars: simple, but memory-bound, and a second query model next to SQL.

## Consequences

- Data is scanned from the source into DuckDB, so very large tables will need sampling. This is fine at benchmark sizes (up to TPC-H scale factor 1).
- Supporting a new source type means it needs a DuckDB extension or a loader into DuckDB.
- Pandas and Polars are not core dependencies.

Source: `.wayfinder/006-phase1-stack.md`.
