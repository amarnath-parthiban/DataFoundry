"""Attach a source database to DuckDB read-only (ADR 0006).

Shared by Schema Archaeologist and Data Mirage; it imports neither. Source names are untrusted:
they only ever reach SQL as quoted identifiers or literals.
"""

from pathlib import Path

import duckdb
from sqlalchemy.engine import make_url

ALIAS = "src"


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
    """Attach the source as `ALIAS`, read-only. `kind` is `sqlite` or `postgresql`; the URL
    never holds a password."""
    parsed = make_url(url)
    if kind == "sqlite":
        _load(connection, "sqlite")
        path = str(Path(parsed.database or "").resolve())
        connection.execute(f"ATTACH {literal(path)} AS {ALIAS} (TYPE sqlite, READ_ONLY)")
        return
    if kind != "postgresql":
        raise ValueError(f"Unsupported source kind {kind!r}.")
    _load(connection, "postgres")
    options = {
        "HOST": parsed.host or "127.0.0.1",
        "PORT": str(parsed.port or 5432),
        "DATABASE": parsed.database or "",
        "USER": parsed.username or "",
        "PASSWORD": password or "",
    }
    # A temporary secret keeps the password out of the ATTACH string and any error that quotes it.
    connection.execute(
        f"CREATE TEMPORARY SECRET {ALIAS}_secret (TYPE postgres, "
        + ", ".join(f"{key} {literal(value)}" for key, value in options.items())
        + ")"
    )
    connection.execute(f"ATTACH '' AS {ALIAS} (TYPE postgres, SECRET {ALIAS}_secret, READ_ONLY)")


def _load(connection: duckdb.DuckDBPyConnection, extension: str) -> None:
    """Install (downloaded once from DuckDB's signed repository, then cached) and load."""
    connection.install_extension(extension)
    connection.load_extension(extension)
