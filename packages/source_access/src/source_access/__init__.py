"""Attach a source database to DuckDB read-only (ADR 0006).

Shared by Schema Archaeologist and Data Mirage; it imports neither. Source names are untrusted:
they only ever reach SQL as quoted identifiers or literals.
"""

from pathlib import Path

import duckdb
from sqlalchemy.engine import make_url

ALIAS = "src"
# Server kinds: DuckDB extension and secret type, its settings' prefix, and default port.
_SERVERS = {"postgresql": ("postgres", "pg", 5432), "mysql": ("mysql", "mysql", 3306)}
# Folder sources: each file with one of these suffixes is a view, read by this function.
_FILE_READERS = {".parquet": "read_parquet", ".csv": "read_csv"}


def identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def table(connection: duckdb.DuckDBPyConnection, qualified_name: str) -> str:
    """The attached source's table `<schema>.<name>` as a SQL reference. Either part may hold a
    '.', so the split is looked up in the source's catalog rather than guessed."""
    found = connection.execute(
        "SELECT table_schema, table_name FROM information_schema.tables"
        " WHERE table_catalog = ? AND table_schema || '.' || table_name = ?",
        [ALIAS, qualified_name],
    ).fetchall()
    if len(found) != 1:
        raise duckdb.CatalogException(f"The source has no single table {qualified_name!r}.")
    schema, name = found[0]
    return f"{ALIAS}.{identifier(schema)}.{identifier(name)}"


def attach_read_only(
    connection: duckdb.DuckDBPyConnection,
    kind: str,
    url: str,
    password: str | None,
) -> None:
    """Attach the source as `ALIAS`, read-only. `kind` is `sqlite`, `duckdb`, `files` (a folder
    of Parquet and CSV files), `postgresql` or `mysql`; the URL never holds a password."""
    parsed = make_url(url)
    path = Path(parsed.database or "").resolve()
    if kind in ("sqlite", "duckdb"):
        if kind == "sqlite":
            load_extension(connection, "sqlite")
        # An explicit type: DuckDB would otherwise pick the reader from the file's header.
        connection.execute(f"ATTACH {literal(str(path))} AS {ALIAS} (TYPE {kind}, READ_ONLY)")
        return
    if kind == "files":
        _attach_folder(connection, path)
        return
    if kind not in _SERVERS:
        raise ValueError(f"Unsupported source kind {kind!r}.")
    server, prefix, port = _SERVERS[kind]
    load_extension(connection, server)
    # Read at ATTACH. Left on, DuckDB 2 runs a whole query on the server, where the caller's
    # memory limit does not hold and an interrupt does not stop it.
    connection.execute(f"SET {prefix}_enable_remote_pushdown = false")
    options = {
        "HOST": parsed.host or "127.0.0.1",
        "PORT": str(parsed.port or port),
        "DATABASE": parsed.database or "",
        "USER": parsed.username or "",
        "PASSWORD": password or "",
    }
    # A temporary secret keeps the password out of the ATTACH string and any error that quotes it.
    connection.execute(
        f"CREATE TEMPORARY SECRET {ALIAS}_secret (TYPE {server}, "
        + ", ".join(f"{key} {literal(value)}" for key, value in options.items())
        + ")"
    )
    connection.execute(f"ATTACH '' AS {ALIAS} (TYPE {server}, SECRET {ALIAS}_secret, READ_ONLY)")


def _attach_folder(connection: duckdb.DuckDBPyConnection, folder: Path) -> None:
    """Each Parquet or CSV file directly in the folder becomes the view `main.<file stem>`.
    The views only read the files; nothing declares a Key or a Relationship."""
    # shortcut: top-level .parquet and .csv files only; add globs or compressed CSV when asked.
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in _FILE_READERS)
    stems = [p.stem.lower() for p in files]  # DuckDB names are case-insensitive
    if len(set(stems)) != len(stems):
        raise ValueError("Two files in the folder have the same name before the suffix.")
    connection.execute(f"ATTACH ':memory:' AS {ALIAS}")
    for file in files:
        reader = _FILE_READERS[file.suffix.lower()]
        connection.execute(
            f"CREATE VIEW {ALIAS}.main.{identifier(file.stem)} AS "  # noqa: S608 - quoted
            f"SELECT * FROM {reader}({literal(str(file))})"
        )


def load_extension(connection: duckdb.DuckDBPyConnection, extension: str) -> None:
    """Install (downloaded once from DuckDB's signed repository, then cached) and load."""
    connection.install_extension(extension)
    connection.load_extension(extension)
