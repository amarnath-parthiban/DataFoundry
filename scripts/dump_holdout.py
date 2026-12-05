"""Dump a holdout once, by name (tickets 008 and 015).

    uv run python -I scripts/dump_holdout.py musicbrainz
    $env:CTU_RELATIONAL_PASSWORD = "<the guest password published on the dataset page>"
    uv run python -I scripts/dump_holdout.py ctu_financial

Each holdout becomes one SQLite file with its source's primary keys, unique constraints and
foreign keys declared, `<DATAFOUNDRY_BENCHMARK_DIR>/holdout/<name>-<date>.db`, never committed.
The script then writes the holdout's package data to `evaluation/holdout/<name>/`: `source.json`
(the file's sha256 pin and where it came from) and an empty `undeclared_but_valid.json` (a holdout
is never reviewed). It never writes a holdout's package data twice.

- `musicbrainz`, sealed (ticket 015): MetaBrainz's sample data dump and the schema scripts of
  musicbrainz-server at a pinned commit, downloaded once over https into their own directory,
  `<DATAFOUNDRY_BENCHMARK_DIR>/holdout/musicbrainz-downloads/`, and pinned in `source.json`. A
  rerun after a failed build reuses the downloads. Once pinned, a rerun rebuilds the file from the
  pinned downloads, fetching any that are missing: each download and the result must match their
  pins, and the package data is left as it is. Its ground truth is not written: it is derived
  from the file's declarations when the holdout is scored, so its answers never enter the
  repository.
- `ctu_financial`, retired (ticket 015): CTU publishes Financial only on its public MariaDB server,
  not as a file. It is read through DuckDB's `mysql` extension, read-only, and its ground truth is
  written to `ground_truth.json`, as it was in 2026-11. Once pinned, a rerun is refused.

It prints only paths, hashes and counts: never a table or column name, so nobody looks at the
holdout before a release evaluates it.
"""

import json
import os
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import duckdb

from schema_archaeologist.evaluation import benchmarks, musicbrainz
from schema_archaeologist.evaluation.benchmarks import LocalDumpSource

HOST, PORT, USER, DATABASE = "relational.fel.cvut.cz", 3306, "guest", "financial"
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

# MusicBrainz: the sample dump of 2026-12-01, and the production release that wrote it.
MB_DUMP = (
    "https://data.metabrainz.org/pub/musicbrainz/data/sample/20261201-000001/mbdump-sample.tar.xz"
)
MB_RELEASE, MB_COMMIT = "v-2026-09-21.0", "c93f815cbfe10f1c5ba0b752a8ef878a15ee68df"
MB_SCHEMA = (
    f"https://raw.githubusercontent.com/metabrainz/musicbrainz-server/{MB_COMMIT}/admin/sql/"
)
MB_SCRIPTS = (
    "CreateTables.sql",
    "CreatePrimaryKeys.sql",
    "CreateConstraints.sql",
    "CreateFKConstraints.sql",
    "CreateIndexes.sql",
)
MB_SCHEMA_SEQUENCE = "31"  # ACTIVE_SCHEMA_SEQUENCE in lib/DBDefs/Default.pm at MB_COMMIT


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


def _ctu_financial(partial: Path, stamp: datetime) -> dict[str, Any]:
    password = os.environ["CTU_RELATIONAL_PASSWORD"]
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
    print(f"{len(clauses)} tables")
    return {
        "origin": f"mysql://{USER}@{HOST}:{PORT}/{DATABASE}, dumped {stamp:%Y-%m-%d}",
        "license": "See https://relational.fel.cvut.cz/dataset/Financial",
    }


def _download(url: str, folder: Path, role: str, sha256: str | None = None) -> dict[str, Any]:
    """One file fetched over https into `folder`, or the copy an earlier run fetched, pinned.
    Given its pinned `sha256`, a file that does not match is deleted and refused, as `fetch`
    does."""
    target = folder / url.rsplit("/", 1)[1]
    if not target.exists():
        partial = target.with_name(target.name + ".partial")
        with benchmarks._https_only(url) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out, 1 << 20)
        partial.replace(target)
    size, digest = target.stat().st_size, benchmarks.sha256_of(target)
    if sha256 is not None and digest != sha256:
        target.unlink()
        raise benchmarks.BenchmarkError(
            f"{target.name} has sha256 {digest}, expected {sha256}. The copy was deleted."
        )
    return {"url": url, "filename": target.name, "sha256": digest, "size": size, "role": role}


def _musicbrainz(partial: Path, stamp: datetime, pinned: LocalDumpSource | None) -> dict[str, Any]:
    folder = partial.parent / "musicbrainz-downloads"
    folder.mkdir(exist_ok=True)
    if pinned is None:
        wanted: list[tuple[str, str, str | None]] = [(MB_DUMP, "archive", None)]
        wanted += [(MB_SCHEMA + script, "script", None) for script in MB_SCRIPTS]
    else:
        wanted = [(f.url, f.role, f.sha256) for f in pinned.files]
    downloads = [_download(url, folder, role, sha256) for url, role, sha256 in wanted]
    archive = folder / downloads[0]["filename"]
    scripts = [folder / d["filename"] for d in downloads[1:]]
    _, metadata = musicbrainz.read_index(archive)
    if metadata.get("SCHEMA_SEQUENCE") != MB_SCHEMA_SEQUENCE:
        raise benchmarks.BenchmarkError(
            f"The dump's schema sequence is {metadata.get('SCHEMA_SEQUENCE')!r}, but the pinned "
            f"schema scripts are for {MB_SCHEMA_SEQUENCE}."
        )
    tables = musicbrainz.parse_schema(p.read_text(encoding="utf-8") for p in scripts)
    kept, rows = musicbrainz.build_sqlite(tables, archive, partial)
    print(f"{kept} of {len(tables)} tables, {rows} rows")
    return {
        "origin": (
            f"MetaBrainz's MusicBrainz sample data dump 20261201-000001 (TIMESTAMP "
            f"{metadata.get('TIMESTAMP')}, schema sequence {MB_SCHEMA_SEQUENCE}), with the schema "
            f"scripts of metabrainz/musicbrainz-server {MB_RELEASE} ({MB_COMMIT}); downloaded "
            f"{stamp:%Y-%m-%d} and built into SQLite by scripts/dump_holdout.py"
        ),
        "license": (
            "MusicBrainz data: see https://musicbrainz.org/doc/About/Data_License and the "
            "archive's COPYING file. Schema scripts: GPL-2.0, metabrainz/musicbrainz-server. "
            "Neither is redistributed."
        ),
        "files": downloads,
    }


DUMPS = ("ctu_financial", "musicbrainz")


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in DUMPS:
        print(f"Usage: dump_holdout.py {{{'|'.join(DUMPS)}}}")
        return 2
    name = sys.argv[1]
    if name == "ctu_financial" and not os.environ.get("CTU_RELATIONAL_PASSWORD"):
        print("Set CTU_RELATIONAL_PASSWORD to the guest password on the dataset page.")
        return 2
    package = Path(str(files("schema_archaeologist.evaluation"))) / "holdout" / name
    pin = package / "source.json"
    pinned = LocalDumpSource.model_validate_json(pin.read_bytes()) if pin.exists() else None
    if pinned is not None and not pinned.files:
        print(f"{pin} exists: the holdout is dumped once.")
        return 1
    stamp = datetime.now(UTC)
    dumped = pinned.filename if pinned else f"{name}-{stamp:%Y%m%d}.db"
    target = benchmarks.benchmark_dir() / "holdout" / dumped
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    if name == "musicbrainz":
        extra = _musicbrainz(partial, stamp, pinned)
    else:
        extra = _ctu_financial(partial, stamp)
    digest = benchmarks.sha256_of(partial)
    if pinned is not None:
        # Rebuilt from its pinned downloads: the file must match its pin, and the package
        # data stays as it is.
        if digest != pinned.sha256:
            partial.unlink()
            print(f"The rebuilt file has sha256 {digest}, expected {pinned.sha256}: deleted.")
            return 1
        partial.replace(target)
        print(target)
        print(f"sha256 {digest}, as pinned")
        return 0
    partial.replace(target)

    truth = benchmarks.declared_truth(name, target)
    size = target.stat().st_size
    source = {"kind": "local_dump", "filename": target.name, "sha256": digest, "size": size}
    LocalDumpSource.model_validate(source | extra)  # refuse a pin that would not load
    documents: dict[str, Any] = {
        "source.json": source | extra,
        "undeclared_but_valid.json": {"schema_version": 1, "relationships": []},
    }
    if name != benchmarks.SEALED_HOLDOUT:
        documents["ground_truth.json"] = truth.model_dump(mode="json")
    package.mkdir(parents=True, exist_ok=True)
    for filename, document in documents.items():
        (package / filename).write_text(
            json.dumps(document, indent=2) + "\n", encoding="utf-8", newline=""
        )
    print(target)
    print(f"sha256 {digest}, {size} bytes")
    print(f"{len(truth.keys)} Keys, {len(truth.relationships)} Relationships")
    return 0


if __name__ == "__main__":
    sys.exit(main())
