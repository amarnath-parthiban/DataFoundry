"""Benchmark databases with known ground truth (tickets 004, 008, 014).

Each benchmark is package data under `evaluation/benchmarks/<name>/`: `source.json`,
`ground_truth.json`, `undeclared_but_valid.json` and `roles.json`. Dumps are never committed. Each
download is cached in its own directory under `DATAFOUNDRY_BENCHMARK_DIR` (default
`~/.datafoundry/benchmarks`), never executed as a program, and refused on a hash mismatch. TPC-H
is generated locally by DuckDB. `prepare` returns a SQLite file with every declared Key and
Relationship stripped; `evaluation.postgres` prepares the PostgreSQL databases.
"""

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import IO, Annotated, Literal
from uuid import uuid4

import duckdb
from pydantic import BaseModel, ConfigDict, Field

from schema_archaeologist.domain.claims import AssetRole
from schema_archaeologist.domain.sources import DataSource, new_data_source
from schema_archaeologist.domain.structure import DeclaredRelationship, SnapshotStructure
from schema_archaeologist.evaluation.strip import strip_sqlite
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader
from source_access import ALIAS, attach_read_only, identifier, literal, table

GROUND_TRUTH_SCHEMA_VERSION: Literal[1] = 1
# Ticket 015: one holdout is sealed at a time. A holdout retires after the first scored
# evaluation that materially influences model or system changes, and stays an unsealed reference.
SEALED_HOLDOUT = "musicbrainz"
RETIRED_HOLDOUTS = ("ctu_financial",)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PinnedFile(_Frozen):
    url: str
    filename: str
    # None until first pinned: `fetch` then refuses and reports the hash it saw.
    sha256: str | None
    size: int | None = None
    # For a PostgreSQL dump: a SQL script to run, or a zip archive `\copy` may read from.
    role: Literal["script", "archive"] = "script"


class DownloadSource(PinnedFile):
    """A SQLite database file."""

    kind: Literal["download"]
    license: str


class PostgresDumpSource(_Frozen):
    """SQL scripts run in order into a new PostgreSQL database, with any archives unpacked."""

    kind: Literal["postgres_dump"]
    files: tuple[PinnedFile, ...]
    # AdventureWorks: Microsoft's CSVs need converting before PostgreSQL can COPY them.
    convert_csv: bool = False
    # employees: MySQL's INSERTs quote names in backticks, and are too large to send at once.
    mysql_inserts: bool = False
    license: str


class TpchSource(_Frozen):
    kind: Literal["tpch"]
    scale_factor: float
    license: str


class LocalDumpSource(_Frozen):
    """A SQLite file with its declarations, dumped once by a script and pinned by sha256. It
    lives in `<DATAFOUNDRY_BENCHMARK_DIR>/holdout/`, and is never fetched by `eval` or committed."""

    kind: Literal["local_dump"]
    filename: str
    sha256: str
    size: int
    origin: str  # where it was dumped from, and when
    license: str
    # The downloads it was built from, if any, each pinned as it was fetched (ticket 015).
    files: tuple[PinnedFile, ...] = ()


Source = Annotated[
    DownloadSource | TpchSource | PostgresDumpSource | LocalDumpSource,
    Field(discriminator="kind"),
]


class TrueKey(_Frozen):
    asset: str
    columns: tuple[str, ...]


class GroundTruth(_Frozen):
    """Counting rule: Keys are the declared primary keys and unique constraints, each column
    set once; Relationships are the declared foreign keys, one entry per constraint."""

    schema_version: Literal[1] = GROUND_TRUTH_SCHEMA_VERSION
    database: str
    keys: tuple[TrueKey, ...]
    relationships: tuple[DeclaredRelationship, ...]


class NeutralRelationship(_Frozen):
    relationship: DeclaredRelationship
    justification: str


class UndeclaredButValid(_Frozen):
    """Valid Relationships the source does not declare. Predicting one is neutral."""

    schema_version: Literal[1] = GROUND_TRUTH_SCHEMA_VERSION
    relationships: tuple[NeutralRelationship, ...] = ()


class TrueRole(_Frozen):
    asset: str
    role: AssetRole
    justification: str


class Roles(_Frozen):
    """Each table's role, labelled from declared structure and documentation (ticket 016)."""

    schema_version: Literal[1] = GROUND_TRUTH_SCHEMA_VERSION
    roles: tuple[TrueRole, ...] = ()


class Benchmark(_Frozen):
    name: str
    source: Source
    ground_truth: GroundTruth
    undeclared_but_valid: UndeclaredButValid
    # Holdouts have none yet; ticket 016 says how the next sealed one gets them.
    roles: Roles = Roles()


class BenchmarkError(Exception):
    """A benchmark cannot be prepared: an unpinned or mismatched download, for example."""


def benchmark_names() -> list[str]:
    root = files("schema_archaeologist.evaluation") / "benchmarks"
    return sorted(entry.name for entry in root.iterdir() if (entry / "source.json").is_file())


def load_benchmark(name: str, *, holdout: bool = False) -> Benchmark:
    """A benchmark, or with `holdout` a holdout (tickets 008 and 015), which lives apart in
    `evaluation/holdout/` so that `eval` never lists, trains on or scores it."""
    root = (
        files("schema_archaeologist.evaluation") / ("holdout" if holdout else "benchmarks") / name
    )

    def read(filename: str) -> object:
        return json.loads((root / filename).read_text(encoding="utf-8"))

    source = read("source.json")
    if (root / "ground_truth.json").is_file():
        truth = read("ground_truth.json")
    else:
        # A sealed holdout keeps its answers out of the repository (ticket 015): they are
        # derived from its pinned dump's declarations when it is scored.
        truth = declared_truth(name, local_dump(LocalDumpSource.model_validate(source)))
    return Benchmark.model_validate(
        {
            "name": name,
            "source": source,
            "ground_truth": truth,
            "undeclared_but_valid": read("undeclared_but_valid.json"),
            **({"roles": read("roles.json")} if (root / "roles.json").is_file() else {}),
        }
    )


def benchmark_dir() -> Path:
    configured = os.environ.get("DATAFOUNDRY_BENCHMARK_DIR")
    return Path(configured) if configured else Path.home() / ".datafoundry" / "benchmarks"


def rebuildable(cache: Path | None = None) -> list[Path]:
    """The prepared databases and work folders of the public benchmarks, which the next `eval`
    makes again from the kept downloads. By name: a holdout's files, and anything else in a
    folder the user chose, are not listed."""
    cache = cache or benchmark_dir()
    return sorted(
        path
        for folder in ("stripped", "work")
        for name in benchmark_names()
        for path in (cache / folder).glob(f"{name}-*")
    )


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class PreparedDatabase:
    """A stripped benchmark ready to analyze, and the hash that identifies it in `trained_on`.

    For a SQLite file the hash is the file's sha256. For a PostgreSQL database it is the sha256
    of the preparation version and the pinned source hashes it was built from."""

    source: DataSource
    password: str | None = field(repr=False)
    sha256: str
    engine: str

    @classmethod
    def sqlite(cls, name: str, path: Path) -> "PreparedDatabase":
        source = new_data_source(
            id=uuid4(),
            name=name,
            url=f"sqlite:///{path.as_posix()}",
            password_env=None,
            added_at=datetime.now(UTC),
        )
        return cls(source=source, password=None, sha256=sha256_of(path), engine="sqlite")


def local_copies(name: str, stripped: Path) -> dict[str, PreparedDatabase]:
    """A stripped SQLite benchmark and, copied from it once and kept beside it, a DuckDB file and a
    folder of Parquet files: one database on three local engines, for engine parity."""
    duck = stripped.with_suffix(".duckdb")
    folder = stripped.with_name(f"{stripped.stem}-parquet")
    if not duck.exists():
        _copy_sqlite(stripped, duck, folder)
    sqlite = PreparedDatabase.sqlite(name, stripped)
    urls = {"duckdb": f"duckdb:///{duck.as_posix()}", "parquet": f"files:///{folder.as_posix()}"}
    return {"sqlite": sqlite} | {
        engine: replace(
            sqlite,
            source=new_data_source(
                id=uuid4(), name=name, url=url, password_env=None, added_at=datetime.now(UTC)
            ),
            engine=engine,
        )
        for engine, url in urls.items()
    }


def _copy_sqlite(stripped: Path, duck: Path, folder: Path) -> None:
    """Each table of the SQLite file into the DuckDB file and into `<folder>/<table>.parquet`, with
    the column types DuckDB reads from SQLite."""
    partial = duck.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    connection = duckdb.connect(str(partial))
    try:
        attach_read_only(connection, "sqlite", f"sqlite:///{stripped.as_posix()}", None)
        tables = connection.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = ?", [ALIAS]
        ).fetchall()
        for (name,) in tables:
            source = table(connection, f"main.{name}")
            connection.execute(f"CREATE TABLE {identifier(name)} AS SELECT * FROM {source}")  # noqa: S608
            target = literal(str(folder / f"{name}.parquet"))
            connection.execute(f"COPY {identifier(name)} TO {target} (FORMAT parquet)")
    finally:
        connection.close()
    partial.replace(duck)


Opener = Callable[[str], IO[bytes]]


def _https_only(url: str) -> IO[bytes]:
    if not url.startswith("https://"):
        raise BenchmarkError("Benchmark downloads must use https.")
    response = urllib.request.urlopen(url, timeout=120)  # noqa: S310 - https, checked above
    if not response.geturl().startswith("https://"):  # urlopen follows redirects, even to http
        response.close()
        raise BenchmarkError("Benchmark downloads must use https, after any redirect too.")
    return response  # type: ignore[no-any-return]


def fetch(source: PinnedFile, cache: Path, open_url: Opener = _https_only) -> Path:
    """The cached download, fetched first if missing, alone in its own directory. Refuses an
    unpinned or wrong hash."""
    target = cache / "downloads" / Path(source.filename).stem / source.filename
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with (
            tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as partial,
            open_url(source.url) as response,
        ):
            for block in iter(lambda: response.read(1 << 20), b""):
                partial.write(block)
        Path(partial.name).replace(target)
    actual = sha256_of(target)
    if source.sha256 is None:
        raise BenchmarkError(
            f"{source.filename} is not pinned. Its sha256 is {actual}; review the file, "
            "then record that hash in source.json."
        )
    if actual != source.sha256:
        target.unlink()
        raise BenchmarkError(
            f"{source.filename} has sha256 {actual}, expected {source.sha256}. "
            "The cached copy was deleted."
        )
    return target


def generate_tpch(scale_factor: float, target: Path) -> None:
    """TPC-H via DuckDB's dbgen, copied into SQLite with DuckDB's declared column types."""
    connection = duckdb.connect(":memory:")
    try:
        for extension in ("tpch", "sqlite"):
            connection.install_extension(extension)
            connection.load_extension(extension)
        connection.execute("CALL dbgen(sf = ?)", [scale_factor])
        names = [name for (name,) in connection.execute("SHOW TABLES").fetchall()]
        with sqlite3.connect(target) as out:
            for name in names:
                columns = connection.execute(f"DESCRIBE {name}").fetchall()
                definition = ", ".join(f"{column} {data_type}" for column, data_type, *_ in columns)
                out.execute(f"CREATE TABLE {name} ({definition})")
        out.close()
        path = str(target).replace("'", "''")
        connection.execute(f"ATTACH '{path}' AS out (TYPE sqlite)")
        for name in names:
            connection.execute(f"INSERT INTO out.main.{name} SELECT * FROM memory.main.{name}")  # noqa: S608
    finally:
        connection.close()


def prepare(benchmark: Benchmark, cache: Path | None = None) -> Path:
    """A SQLite file of the benchmark with no declared Keys or Relationships, built once."""
    cache = cache or benchmark_dir()
    source = benchmark.source
    if isinstance(source, PostgresDumpSource):
        raise BenchmarkError(
            f"{benchmark.name} is a PostgreSQL dump: prepare it on a PostgreSQL server."
        )
    if isinstance(source, TpchSource):
        stamp = f"sf{source.scale_factor}"
    else:
        stamp = (source.sha256 or "unpinned")[:12]
    if isinstance(source, LocalDumpSource):
        dumped = local_dump(source, cache)
    target = cache / "stripped" / f"{benchmark.name}-{stamp}.db"
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    if isinstance(source, DownloadSource):
        strip_sqlite(fetch(source, cache), partial)
    elif isinstance(source, LocalDumpSource):
        strip_sqlite(dumped, partial)
    else:
        generate_tpch(source.scale_factor, partial)
    partial.replace(target)
    return target


def local_dump(source: LocalDumpSource, cache: Path | None = None) -> Path:
    """The dumped file, refused unless it matches its pin."""
    path = (cache or benchmark_dir()) / "holdout" / source.filename
    if not path.is_file():
        raise BenchmarkError(f"{path} is missing: dump it with scripts/dump_holdout.py.")
    if (seen := sha256_of(path)) != source.sha256:
        raise BenchmarkError(f"{path} has sha256 {seen}, expected {source.sha256}.")
    return path


def declared_truth(database: str, path: Path) -> GroundTruth:
    """Ground truth from a SQLite file that still has its declarations."""
    source = PreparedDatabase.sqlite(database, path).source
    return derive_ground_truth(database, SqlAlchemySchemaReader().read(source, None))


def derive_ground_truth(database: str, structure: SnapshotStructure) -> GroundTruth:
    """Ground truth under the counting rule, from a structure that still has its declarations."""
    keys = {(key.asset, frozenset(key.columns)): key for key in structure.keys}
    return GroundTruth(
        database=database,
        keys=tuple(TrueKey(asset=key.asset, columns=key.columns) for key in keys.values()),
        relationships=structure.relationships,
    )
