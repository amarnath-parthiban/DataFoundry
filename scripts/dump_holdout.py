"""Dump the sealed holdout, CTU Financial, once (ticket 008).

    $env:CTU_RELATIONAL_PASSWORD = "<the guest password published on the dataset page>"
    uv run python scripts/dump_holdout.py

CTU publishes Financial only on its public MariaDB server, not as a file. This script reads it
through DuckDB's `mysql` extension, read-only, and writes one SQLite file with the source's
primary keys, unique constraints and foreign keys declared, to
`<DATAFOUNDRY_BENCHMARK_DIR>/holdout/ctu_financial-<date>.db`. It then writes the holdout's
package data: `source.json` (the file's sha256 pin), `ground_truth.json` (derived from the
declarations under the usual counting rule) and an empty `undeclared_but_valid.json` (the
holdout is never reviewed). It refuses to run a second time.

It prints only the file's path and hash and three counts: never a table or column name, so
nobody looks at the holdout before the release evaluates it.
"""

import hashlib
import json
import os
import sqlite3
import sys
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import duckdb

from schema_archaeologist.evaluation import benchmarks
from schema_archaeologist.evaluation.benchmarks import PreparedDatabase
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader

HOST, PORT, USER, DATABASE = "relational.fel.cvut.cz", 3306, "guest", "financial"
NAME = "ctu_financial"
_CONSTRAINTS = """
    SELECT tc.TABLE_NAME, tc.CONSTRAINT_NAME, tc.CONSTRAINT_TYPE, k.COLUMN_NAME,
           k.ORDINAL_POSITION, k.REFERENCED_TABLE_NAME, k.REFERENCED_COLUMN_NAME
    FROM information_schema.TABLE_CONSTRAINTS tc
    JOIN information_schema.KEY_COLUMN_USAGE k
      ON k.CONSTRAINT_SCHEMA = tc.CONSTRAINT_SCHEMA AND k.TABLE_NAME = tc.TABLE_NAME
     AND k.CONSTRAINT_NAME = tc.CONSTRAINT_NAME
    WHERE tc.CONSTRAINT_SCHEMA = 'financial'
      AND tc.CONSTRAINT_TYPE IN ('PRIMARY KEY', 'UNIQUE', 'FOREIGN KEY')
    ORDER BY tc.TABLE_NAME, tc.CONSTRAINT_NAME, k.ORDINAL_POSITION
"""


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _remote(sql: str) -> str:
    """A query run on the server through `mysql_query`. Everything goes through it: attaching
    makes every database on CTU's server a schema, and DuckDB's catalog trips over some of them."""
    return f"SELECT * FROM mysql_query('source', {_literal(sql)})"  # noqa: S608


def _table(name: str) -> str:
    return f"`{DATABASE}`.`" + name.replace("`", "``") + "`"


def _definitions(connection: duckdb.DuckDBPyConnection) -> dict[str, list[str]]:
    """Each table's columns (DuckDB's types) and declarations, as SQLite DDL clauses."""
    tables = [
        t
        for (t,) in connection.execute(
            _remote(
                "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = "
                "'financial' AND TABLE_TYPE = 'BASE TABLE' ORDER BY TABLE_NAME"
            )
        ).fetchall()
    ]
    clauses = {
        t: [
            f"{_quote(c)} {kind}"
            for c, kind, *_ in connection.execute(
                f"DESCRIBE ({_remote(f'SELECT * FROM {_table(t)} LIMIT 0')})"  # noqa: S608 - names quoted by _table
            ).fetchall()
        ]
        for t in tables
    }
    constraints: dict[tuple[str, str, str], list[tuple[str, str | None, str | None]]] = {}
    rows = connection.execute(_remote(_CONSTRAINTS)).fetchall()
    for table, name, kind, column, _, ref_table, ref_column in rows:
        constraints.setdefault((table, name, kind), []).append((column, ref_table, ref_column))
    for (table, _, kind), columns in constraints.items():
        own = ", ".join(_quote(c) for c, _, _ in columns)
        if kind == "PRIMARY KEY":
            clauses[table].append(f"PRIMARY KEY ({own})")
        elif kind == "UNIQUE":
            clauses[table].append(f"UNIQUE ({own})")
        else:
            referenced = columns[0][1] or ""
            theirs = ", ".join(_quote(r or "") for _, _, r in columns)
            clauses[table].append(f"FOREIGN KEY ({own}) REFERENCES {_quote(referenced)} ({theirs})")
    return clauses


def main() -> int:
    password = os.environ.get("CTU_RELATIONAL_PASSWORD")
    if not password:
        print("Set CTU_RELATIONAL_PASSWORD to the guest password on the dataset page.")
        return 2
    package = Path(str(files("schema_archaeologist.evaluation"))) / "holdout" / NAME
    if (package / "source.json").exists():
        print(f"{package / 'source.json'} exists: the holdout is dumped once.")
        return 1
    stamp = datetime.now(UTC)
    target = benchmarks.benchmark_dir() / "holdout" / f"{NAME}-{stamp:%Y%m%d}.db"
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)

    connection = duckdb.connect(":memory:")
    try:
        connection.install_extension("mysql")
        connection.load_extension("mysql")
        connection.execute(
            f"CREATE TEMPORARY SECRET ctu (TYPE mysql, HOST {_literal(HOST)}, PORT {PORT}, "
            f"DATABASE {_literal(DATABASE)}, USER {_literal(USER)}, "
            f"PASSWORD {_literal(password)})"
        )
        connection.execute("ATTACH '' AS source (TYPE mysql, SECRET ctu, READ_ONLY)")
        clauses = _definitions(connection)
        with sqlite3.connect(partial) as out:
            for table, parts in clauses.items():
                out.execute(f"CREATE TABLE {_quote(table)} ({', '.join(parts)})")
        out.close()
        connection.install_extension("sqlite")
        connection.load_extension("sqlite")
        connection.execute(f"ATTACH {_literal(str(partial))} AS out (TYPE sqlite)")
        for table in clauses:
            connection.execute(
                f"INSERT INTO out.main.{_quote(table)} "  # noqa: S608
                + _remote(f"SELECT * FROM {_table(table)}")  # noqa: S608 - names quoted by _table
            )
    finally:
        connection.close()
    partial.replace(target)

    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    structure = SqlAlchemySchemaReader().read(PreparedDatabase.sqlite(NAME, target).source, None)
    truth = benchmarks.derive_ground_truth(NAME, structure)
    source = {
        "kind": "local_dump",
        "filename": target.name,
        "sha256": digest,
        "size": target.stat().st_size,
        "origin": f"mysql://{USER}@{HOST}:{PORT}/{DATABASE}, dumped {stamp:%Y-%m-%d}",
        "license": "See https://relational.fel.cvut.cz/dataset/Financial",
    }
    package.mkdir(parents=True, exist_ok=True)
    documents = {
        "source.json": source,
        "ground_truth.json": truth.model_dump(mode="json"),
        "undeclared_but_valid.json": {"schema_version": 1, "relationships": []},
    }
    for filename, document in documents.items():
        (package / filename).write_text(
            json.dumps(document, indent=2) + "\n", encoding="utf-8", newline=""
        )
    print(target)
    print(f"sha256 {digest}")
    print(
        f"{len(clauses)} tables, {len(truth.keys)} Keys, {len(truth.relationships)} Relationships"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
