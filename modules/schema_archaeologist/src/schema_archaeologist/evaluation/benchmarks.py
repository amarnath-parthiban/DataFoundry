"""Benchmark databases with known ground truth (tickets 004, 008, 014).

Each benchmark is package data under `evaluation/benchmarks/<name>/`: `source.json`,
`ground_truth.json` and `undeclared_but_valid.json`. Dumps are never committed. A download is
cached in `DATAFOUNDRY_BENCHMARK_DIR` (default `~/.datafoundry/benchmarks`) and refused on a
hash mismatch. TPC-H is generated locally by DuckDB. `prepare` returns a SQLite file with every
declared Key and Relationship stripped.
"""

import hashlib
import json
import os
import sqlite3
import tempfile
import urllib.request
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import IO, Annotated, Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field

from schema_archaeologist.domain.structure import DeclaredRelationship, SnapshotStructure
from schema_archaeologist.evaluation.strip import strip_sqlite

GROUND_TRUTH_SCHEMA_VERSION: Literal[1] = 1


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DownloadSource(_Frozen):
    kind: Literal["download"]
    url: str
    filename: str
    # None until first pinned: `fetch` then refuses and reports the hash it saw.
    sha256: str | None
    size: int | None = None
    license: str


class TpchSource(_Frozen):
    kind: Literal["tpch"]
    scale_factor: float
    license: str


Source = Annotated[DownloadSource | TpchSource, Field(discriminator="kind")]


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


class Benchmark(_Frozen):
    name: str
    source: Source
    ground_truth: GroundTruth
    undeclared_but_valid: UndeclaredButValid


class BenchmarkError(Exception):
    """A benchmark cannot be prepared: an unpinned or mismatched download, for example."""


def benchmark_names() -> list[str]:
    root = files("schema_archaeologist.evaluation") / "benchmarks"
    return sorted(entry.name for entry in root.iterdir() if (entry / "source.json").is_file())


def load_benchmark(name: str) -> Benchmark:
    root = files("schema_archaeologist.evaluation") / "benchmarks" / name

    def read(filename: str) -> object:
        return json.loads((root / filename).read_text(encoding="utf-8"))

    return Benchmark.model_validate(
        {
            "name": name,
            "source": read("source.json"),
            "ground_truth": read("ground_truth.json"),
            "undeclared_but_valid": read("undeclared_but_valid.json"),
        }
    )


def benchmark_dir() -> Path:
    configured = os.environ.get("DATAFOUNDRY_BENCHMARK_DIR")
    return Path(configured) if configured else Path.home() / ".datafoundry" / "benchmarks"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


Opener = Callable[[str], IO[bytes]]


def _https_only(url: str) -> IO[bytes]:
    if not url.startswith("https://"):
        raise BenchmarkError("Benchmark downloads must use https.")
    return urllib.request.urlopen(url, timeout=120)  # type: ignore[no-any-return]  # noqa: S310


def fetch(source: DownloadSource, cache: Path, open_url: Opener = _https_only) -> Path:
    """The cached download, fetched first if missing. Refuses an unpinned or wrong hash."""
    target = cache / "downloads" / source.filename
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
    if isinstance(source, TpchSource):
        stamp = f"sf{source.scale_factor}"
    else:
        stamp = (source.sha256 or "unpinned")[:12]
    target = cache / "stripped" / f"{benchmark.name}-{stamp}.db"
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    if isinstance(source, DownloadSource):
        strip_sqlite(fetch(source, cache), partial)
    else:
        generate_tpch(source.scale_factor, partial)
    partial.replace(target)
    return target


def derive_ground_truth(database: str, structure: SnapshotStructure) -> GroundTruth:
    """Ground truth under the counting rule, from a structure that still has its declarations."""
    keys = {(key.asset, frozenset(key.columns)): key for key in structure.keys}
    return GroundTruth(
        database=database,
        keys=tuple(TrueKey(asset=key.asset, columns=key.columns) for key in keys.values()),
        relationships=structure.relationships,
    )
