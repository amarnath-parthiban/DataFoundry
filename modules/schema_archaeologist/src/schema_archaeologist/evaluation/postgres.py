r"""PostgreSQL benchmarks (tickets 004, 008): each one loaded into its own database and stripped.

A benchmark's database is `datafoundry_bench_<name>_<identity[:12]>` on the server whose
maintenance database URL is in DATAFOUNDRY_BENCHMARK_DATABASE_URL. It is built once, then
reused: a COMMENT marks it complete, and an incomplete one is dropped and rebuilt. No other
database on the server is touched.

Downloaded SQL is data, not trusted code. The control is the sha256 pin of a file someone has
reviewed. On top of that, a tripwire (not a parser or a sandbox) refuses SQL matching a deny-list
of things that reach outside the database: COPY to or from a program or a server file, file and
large-object functions, roles, ALTER SYSTEM, and extensions other than two contrib ones. Ownership
and privilege statements are dropped, and so are psql meta-commands except `\copy`, which may
read only a file extracted from the benchmark's own pinned archive.
"""

import hashlib
import re
import sqlite3
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import duckdb
import psycopg
from sqlalchemy.engine import URL, make_url

from schema_archaeologist.domain.sources import new_data_source
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.evaluation.benchmarks import (
    Benchmark,
    BenchmarkError,
    DownloadSource,
    LocalDumpSource,
    PostgresDumpSource,
    PreparedDatabase,
    TpchSource,
    benchmark_dir,
    fetch,
    local_dump,
)
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader

# Changing how a database is prepared changes this, so existing benchmark databases are rebuilt.
PREPARATION_VERSION = "1"
_COMPLETE = "datafoundry benchmark: prepared"
_ALLOWED_EXTENSIONS = {"uuid-ossp", "tablefunc"}
_DENIED = re.compile(
    r"\b(?:TO|FROM)\s+PROGRAM\b"
    r"|\bALTER\s+SYSTEM\b"
    r"|\b(?:CREATE|ALTER|DROP)\s+(?:ROLE|USER|GROUP|DATABASE|TABLESPACE)\b"
    r"|\bSET\s+(?:SESSION\s+)?(?:ROLE|SESSION\s+AUTHORIZATION)\b"
    r"|\blo_(?:import|export|from_bytea|put)\b"
    r"|\bpg_(?:read_file|read_binary_file|ls_dir|stat_file|file_)\w*"
    r"|\bdblink\w*|\bpostgres_fdw\b|\bCREATE\s+(?:SERVER|LANGUAGE|FOREIGN)\b"
    r"|\bCOPY\b[^;]*\b(?:FROM|TO)\s+(?:E?'|STDOUT)",
    re.IGNORECASE,
)
_EXTENSION = re.compile(r'\bCREATE\s+EXTENSION\s+(?:IF\s+NOT\s+EXISTS\s+)?"?([\w-]+)"?', re.I)
_COMMENT_LINE = re.compile(r"^\s*--.*$", re.MULTILINE)
_COPY_STDIN = re.compile(r"^COPY\s+[^;]+\s+FROM\s+stdin\s*;\s*$", re.IGNORECASE)
_META_COPY = re.compile(r"^\\copy\s+(\S+)\s+FROM\s+'([^']+)'\s*(.*?);?\s*$", re.IGNORECASE)
# Lines that are skipped, never run. The benchmark's own database is already there.
_DROPPED = re.compile(
    r"^(?:ALTER\s+.+\s+OWNER\s+TO\s+\S+|GRANT\s.+|REVOKE\s.+"
    r"|DROP\s+DATABASE\s+IF\s+EXISTS\s+\w+|CREATE\s+DATABASE\s+\w+);\s*$",
    re.I,
)


def identity(benchmark: Benchmark) -> str:
    source = benchmark.source
    if isinstance(source, TpchSource):
        pins = f"tpch-sf{source.scale_factor}"
    elif isinstance(source, DownloadSource | LocalDumpSource):
        pins = source.sha256 or "unpinned"
    else:
        pins = ",".join(f.sha256 or "unpinned" for f in source.files)
    text = f"{PREPARATION_VERSION}:postgresql:{benchmark.name}:{pins}"
    return hashlib.sha256(text.encode()).hexdigest()


def _conninfo(url: URL) -> str:
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


@contextmanager
def _admin(server_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(_conninfo(make_url(server_url)), autocommit=True) as connection:
        yield connection


def _without_password(url: URL) -> str:
    """A DataSource URL: the password travels separately (`source add` refuses one in a URL)."""
    return URL.create(
        "postgresql", url.username, None, url.host, url.port, url.database
    ).render_as_string(hide_password=False)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def prepare_postgres(
    benchmark: Benchmark, server_url: str, cache: Path | None = None
) -> PreparedDatabase:
    """The benchmark's stripped database on the server, built the first time it is asked for."""
    cache = cache or benchmark_dir()
    digest = identity(benchmark)
    name = f"datafoundry_bench_{benchmark.name}_{digest[:12]}"
    with _admin(server_url) as admin:
        found = admin.execute(
            "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s",
            (name,),
        ).fetchone()
        if found is None or found[0] != _COMPLETE:
            if found is not None:
                admin.execute(f"DROP DATABASE {_quote(name)} WITH (FORCE)")
            admin.execute(f"CREATE DATABASE {_quote(name)}")
            try:
                _build(benchmark, make_url(server_url).set(database=name), cache)
            except BaseException:
                admin.execute(f"DROP DATABASE {_quote(name)} WITH (FORCE)")
                raise
            admin.execute(f"COMMENT ON DATABASE {_quote(name)} IS '{_COMPLETE}'")
    url = make_url(server_url).set(database=name)
    password = url.password if isinstance(url.password, str) else None
    source = new_data_source(
        id=uuid4(),
        name=benchmark.name,
        url=_without_password(url),
        password_env=None,
        added_at=datetime.now(UTC),
    )
    return PreparedDatabase(source=source, password=password, sha256=digest, engine="postgresql")


def declared_structure(
    benchmark: Benchmark, server_url: str, cache: Path | None = None
) -> SnapshotStructure:
    """The benchmark's structure with its declarations, from a scratch database that is dropped
    afterwards. Ground truth is derived from it."""
    name = f"datafoundry_bench_declared_{uuid4().hex[:12]}"
    url = make_url(server_url).set(database=name)
    with _admin(server_url) as admin:
        admin.execute(f"CREATE DATABASE {_quote(name)}")
        try:
            _build(benchmark, url, cache or benchmark_dir(), strip=False)
            source = new_data_source(
                id=uuid4(),
                name=benchmark.name,
                url=_without_password(url),
                password_env=None,
                added_at=datetime.now(UTC),
            )
            password = url.password if isinstance(url.password, str) else None
            return SqlAlchemySchemaReader().read(source, password)
        finally:
            admin.execute(f"DROP DATABASE {_quote(name)} WITH (FORCE)")


def _build(benchmark: Benchmark, url: URL, cache: Path, *, strip: bool = True) -> None:
    source = benchmark.source
    if isinstance(source, PostgresDumpSource):
        workdir = cache / "work" / f"{benchmark.name}-{identity(benchmark)[:12]}"
        files = [fetch(f, cache) for f in source.files]
        workdir.mkdir(parents=True, exist_ok=True)
        for pinned, path in zip(source.files, files, strict=True):
            if pinned.role == "archive":
                _extract(path, workdir, source.convert_csv)
        with psycopg.connect(_conninfo(url), autocommit=True) as connection:
            for pinned, path in zip(source.files, files, strict=True):
                if pinned.role == "script":
                    script = path.read_text(encoding="utf-8")
                    for part in mysql_inserts(script) if source.mysql_inserts else [script]:
                        run_script(connection, part, workdir)
    else:
        with _duckdb_postgres(url, read_only=False) as connection:
            connection.execute("CREATE SCHEMA IF NOT EXISTS pg.main")
            if isinstance(source, TpchSource):
                _load_extension(connection, "tpch")
                connection.execute("CALL dbgen(sf = ?)", [source.scale_factor])
                origin = "memory.main"
            else:
                _load_extension(connection, "sqlite")
                dumped = (
                    fetch(source, cache)
                    if isinstance(source, DownloadSource)
                    else local_dump(source, cache)
                )
                sqlite_file = str(dumped).replace("'", "''")
                connection.execute(f"ATTACH '{sqlite_file}' AS origin (TYPE sqlite, READ_ONLY)")
                origin = "origin.main"
            names = [
                n
                for (n,) in connection.execute(
                    "SELECT table_name FROM duckdb_tables() WHERE database_name || '.' || "
                    "schema_name = ?",
                    [origin],
                ).fetchall()
            ]
            for table in names:
                connection.execute(
                    f"CREATE TABLE pg.main.{_quote(table)} AS "  # noqa: S608
                    f"SELECT * FROM {origin}.{_quote(table)}"
                )
    if strip:
        strip_postgres(url)


def check_statement(sql: str) -> None:
    """Refuse SQL that would reach outside the benchmark's own database. Whole-line `--`
    comments are skipped, since install notes quote commands such as CREATE DATABASE."""
    sql = _COMMENT_LINE.sub("", sql)
    if match := _DENIED.search(sql):
        raise BenchmarkError(f"Refusing benchmark SQL containing {match.group(0)!r}.")
    for extension in _EXTENSION.findall(sql):
        if extension.lower() not in _ALLOWED_EXTENSIONS:
            raise BenchmarkError(f"Refusing benchmark SQL that creates extension {extension!r}.")


def run_script(connection: psycopg.Connection, script: str, files: Path) -> None:
    """Run a dump the way psql would, within the limits in this module's docstring."""
    lines = iter(script.splitlines())
    buffer: list[str] = []

    def flush() -> None:
        sql = "\n".join(buffer)
        buffer.clear()
        if sql.strip():
            check_statement(sql)
            connection.execute(sql.encode())

    for line in lines:
        if _COPY_STDIN.match(line):
            flush()
            check_statement(line.replace("stdin", ""))
            with connection.cursor().copy(line.rstrip().rstrip(";").encode()) as copy:
                for row in lines:
                    if row == "\\.":
                        break
                    copy.write(row + "\n")
        elif match := _META_COPY.match(line):
            flush()
            table, filename, options = match.groups()
            path = (files / filename).resolve()
            if files.resolve() not in path.parents:
                raise BenchmarkError(f"Refusing \\copy from {filename!r}: outside the archive.")
            statement = f"COPY {table} FROM STDIN {options}"
            check_statement(statement)
            with connection.cursor().copy(statement.encode()) as copy, path.open("rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    copy.write(block)
        elif line.startswith("\\") or _DROPPED.match(line):
            continue
        else:
            buffer.append(line)
    flush()


def mysql_inserts(script: str) -> list[str]:
    """A MySQL dump's statements, one by one, with the backticks around names removed (as
    test_db's own PostgreSQL loader does). For data with no backtick, and no semicolon at the
    end of a line."""
    return re.split(r"(?<=;)\n", script.replace("`", ""))


def _extract(archive: Path, workdir: Path, convert_csv: bool) -> None:
    """Unpack only plain files into `workdir`, converting CSVs if the source asks for it."""
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            name = Path(member.filename).name
            if member.is_dir() or not name or name != member.filename:
                continue
            data = z.read(member)
            if convert_csv and name.lower().endswith(".csv"):
                data = adventureworks_csv(data)
            (workdir / name).write_bytes(data)


_RUBY_WHITESPACE = " \t\n\v\f\r\0"


def _field(part: str, index: int) -> str:
    part = "00" if index == 0 and part == "\0" else part.replace("\0", "")
    if part[:1] == "<" and part[-1:] == ">":
        return f'"{part}"'
    if part[1:2] == "<" and part[-1:] == ">":
        return f'"{part[1:]}"'
    return f'"{part}"' if "\t" in part else part


def adventureworks_csv(raw: bytes) -> bytes:
    """Microsoft's AdventureWorks CSVs, made loadable by PostgreSQL's COPY ... CSV.

    A Python port of `update_csvs.rb` from lorint/AdventureWorks-for-Postgres (MIT): files whose
    first line has `+|` field separators and `&|` row ends become tab-separated rows; a leading
    BOM is dropped; GIF and geography bytes get a `\\x` prefix so `decode` reads them as hex."""
    text = raw.decode("utf-8")
    lines = text.splitlines(keepends=True)
    if not lines:
        return raw
    first = lines[0]
    pipes = "+|" in first
    needed = pipes or first.startswith("﻿") or "&|" in first or "\tE6100000010C" in first
    cleaning = pipes or "&|" in first or "\tE6100000010C" in first
    if not needed:
        return raw
    lines[0] = first.removeprefix("﻿")
    output: list[str] = []
    pending = ""
    for line in lines:
        if pipes:
            line = line.replace("|474946383961", "|\\x474946383961").replace('"', '""')
            while (end := line.find("&|")) >= 0:
                pending += line[:end].strip(_RUBY_WHITESPACE)
                fields = pending.split("+|")
                output.append("\t".join(_field(p, i) for i, p in enumerate(fields)) + "\n")
                pending = ""
                line = line[end + 2 :]
            if line.strip():
                pending += re.sub(r"\r?\n", r"\\n", line)
        elif cleaning:
            output.append(
                line.replace('"', '""')
                .replace("&|\n", "\n")
                .replace("&|\r\n", "\n")
                .replace("\tE6100000010C", "\t\\xE6100000010C")
                .replace("\r\n", "\n")
            )
        else:
            output.append(line)
    return "".join(output).encode("utf-8")


_CONSTRAINTS = r"""
    SELECT format('%%I.%%I', n.nspname, c.relname), con.conname
    FROM pg_constraint con
    JOIN pg_class c ON c.oid = con.conrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE con.contype = %s AND con.conparentid = 0
      AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_%%'
"""
_UNIQUE_INDEXES = r"""
    SELECT format('%I.%I', n.nspname, i.relname)
    FROM pg_index x
    JOIN pg_class i ON i.oid = x.indexrelid
    JOIN pg_namespace n ON n.oid = i.relnamespace
    WHERE x.indisunique
      AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_%'
      AND NOT EXISTS (SELECT 1 FROM pg_constraint con WHERE con.conindid = x.indexrelid)
      AND NOT EXISTS (SELECT 1 FROM pg_inherits h WHERE h.inhrelid = x.indexrelid)
"""


def strip_postgres(url: URL) -> None:
    """Drop every foreign key, then every primary key and unique constraint, then every other
    unique index. Data, columns, types and NOT NULL stay as they were."""
    with psycopg.connect(_conninfo(url), autocommit=True) as connection:
        for contype in ("f", "p", "u"):
            for table, name in connection.execute(_CONSTRAINTS, (contype,)).fetchall():
                connection.execute(f"ALTER TABLE {table} DROP CONSTRAINT {_quote(name)}".encode())
        for (index,) in connection.execute(_UNIQUE_INDEXES).fetchall():
            connection.execute(f"DROP INDEX {index}".encode())


def _load_extension(connection: duckdb.DuckDBPyConnection, extension: str) -> None:
    connection.install_extension(extension)
    connection.load_extension(extension)


@contextmanager
def _duckdb_postgres(url: URL, *, read_only: bool) -> Iterator[duckdb.DuckDBPyConnection]:
    """DuckDB with the PostgreSQL database attached as `pg`; the password goes in a secret, so
    no ATTACH string or error message carries it."""
    connection = duckdb.connect(":memory:")
    try:
        _load_extension(connection, "postgres")
        options = {
            "HOST": url.host or "127.0.0.1",
            "PORT": str(url.port or 5432),
            "DATABASE": url.database or "",
            "USER": url.username or "",
            "PASSWORD": url.password if isinstance(url.password, str) else "",
        }
        connection.execute(
            "CREATE TEMPORARY SECRET pg_secret (TYPE postgres, "
            + ", ".join(f"{k} '{v.replace(chr(39), chr(39) * 2)}'" for k, v in options.items())
            + ")"
        )
        mode = ", READ_ONLY" if read_only else ""
        connection.execute(f"ATTACH '' AS pg (TYPE postgres, SECRET pg_secret{mode})")
        yield connection
    finally:
        connection.close()


def postgres_to_sqlite(prepared: PreparedDatabase, target: Path) -> None:
    """Copy a prepared single-schema PostgreSQL benchmark into SQLite, as table `main.<name>`,
    with DuckDB's column types. Nothing is declared, so the copy is stripped too."""
    url = make_url(prepared.source.url).set(password=prepared.password)
    with _duckdb_postgres(url, read_only=True) as connection:
        _load_extension(connection, "sqlite")
        tables = connection.execute(
            "SELECT schema_name, table_name FROM duckdb_tables() WHERE database_name = 'pg' "
            "AND schema_name NOT IN ('pg_catalog', 'information_schema')"
        ).fetchall()
        schemas = {schema for schema, _ in tables}
        if len(schemas) != 1:
            raise BenchmarkError(f"Only a single-schema benchmark copies to SQLite: {schemas}.")
        with sqlite3.connect(target) as out:
            for schema, table in tables:
                columns = connection.execute(
                    f"DESCRIBE pg.{_quote(schema)}.{_quote(table)}"
                ).fetchall()
                definition = ", ".join(f"{_quote(c)} {t}" for c, t, *_ in columns)
                out.execute(f"CREATE TABLE {_quote(table)} ({definition})")
        out.close()
        path = str(target).replace("'", "''")
        connection.execute(f"ATTACH '{path}' AS out (TYPE sqlite)")
        for schema, table in tables:
            connection.execute(
                f"INSERT INTO out.main.{_quote(table)} "  # noqa: S608
                f"SELECT * FROM pg.{_quote(schema)}.{_quote(table)}"
            )


def prepare_sqlite_copy(
    benchmark: Benchmark, server_url: str, cache: Path | None = None
) -> PreparedDatabase:
    """A SQLite copy of a PostgreSQL benchmark, for engine parity (Northwind, ticket 008)."""
    cache = cache or benchmark_dir()
    prepared = prepare_postgres(benchmark, server_url, cache)
    target = cache / "stripped" / f"{benchmark.name}-from-postgres-{prepared.sha256[:12]}.db"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".partial")
        partial.unlink(missing_ok=True)
        postgres_to_sqlite(prepared, partial)
        partial.replace(target)
    return PreparedDatabase.sqlite(benchmark.name, target)
