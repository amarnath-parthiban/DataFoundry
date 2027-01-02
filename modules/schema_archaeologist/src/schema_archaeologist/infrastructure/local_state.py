"""Schema Archaeologist's app state in one SQLite file, for a person without a server (ADR 0026)."""

import logging
import os
import sqlite3
from contextlib import closing, suppress
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from sqlalchemy import Connection, Engine, NullPool, create_engine

from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.sources import DEFAULT_WORKSPACE_ID
from schema_archaeologist.infrastructure import events
from schema_archaeologist.infrastructure.tables import (
    analysis_run,
    claim,
    column_profile,
    metadata,
    schema_snapshot,
    verdict,
    workspace,
)

logger = logging.getLogger(__name__)

# The file's schema version, kept in its `user_version`. A change to the tables raises it and adds
# the statements that take a file from the version before; a new file gets the tables as they are.
VERSION = 1
UPGRADES: dict[int, tuple[str, ...]] = {}

# Rule 10, ADR 0003: what the migrations protect in PostgreSQL.
APPEND_ONLY = (schema_snapshot, analysis_run, column_profile, claim, verdict)

# How long a write waits for another program's. Storing one run is the longest of them.
BUSY_TIMEOUT_S = 30


def open_state(path: Path) -> Engine:
    """The app state in the file at `path`, created on first use and upgraded when it is older."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # SQLite gives the files it puts beside this one the same mode.
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    # No pool: each use opens the file anew, so a long-running `serve` also notices an upgrade.
    engine = create_engine(
        "sqlite://", creator=partial(_connect, path), poolclass=NullPool, hide_parameters=True
    )
    copy = None
    with engine.begin() as connection:
        if _version(connection) == VERSION:
            return engine
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        found = _version(connection)  # another program may have been first
        if found == 0:
            _create(connection, path)
        elif found < VERSION:
            copy = _upgrade(connection, path, found)
    if found == 0:
        logger.info(
            "Created the local app state, %s. It holds the names of tables and columns, the notes"
            " of Verdicts and, for a run without --no-values, each column's minimum and maximum"
            " value. To use PostgreSQL instead, set DATAFOUNDRY_DATABASE_URL.",
            path,
            extra={"event": events.STATE_CREATED, "version": VERSION},
        )
    if copy is not None:
        logger.info(
            "Upgraded the local app state, %s, from version %s to %s. A copy from before is %s.",
            path,
            found,
            VERSION,
            copy,
            extra={"event": events.STATE_UPGRADED, "from_version": found, "version": VERSION},
        )
    return engine


def state_copies(path: Path) -> list[Path]:
    """The copies saved beside the file at `path` before its upgrades, oldest version first."""
    return sorted(path.parent.glob(f"{path.stem}-v*{path.suffix}"))


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT_S)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        # Without it, INSERT OR REPLACE deletes the old row and no trigger hears of it.
        connection.execute("PRAGMA recursive_triggers = ON")
        ((version,),) = connection.execute("PRAGMA user_version")
        if version > VERSION:
            raise CatalogError(
                f"{path} was written by a newer DataFoundry (version {version} of the file; this"
                f" one knows {VERSION}). Nothing was changed: update DataFoundry to use it."
            )
        if version:
            # With a write-ahead log, reading never waits for a write. The file keeps the mode.
            # While another program is busy the switch can fail: then a later connection makes it.
            with suppress(sqlite3.OperationalError):
                connection.execute("PRAGMA journal_mode = WAL")
    except BaseException:
        connection.close()
        raise
    return connection


def _version(connection: Connection) -> int:
    return int(connection.exec_driver_sql("PRAGMA user_version").scalar_one())


def _create(connection: Connection, path: Path) -> None:
    if connection.exec_driver_sql("SELECT count(*) FROM sqlite_master").scalar_one():
        raise CatalogError(f"{path} is a SQLite file that DataFoundry did not make.")
    metadata.create_all(connection)
    for table in APPEND_ONLY:
        for change in ("UPDATE", "DELETE"):
            connection.exec_driver_sql(
                f"CREATE TRIGGER {table.name}_no_{change.lower()} BEFORE {change} ON {table.name}"
                f" BEGIN SELECT RAISE(ABORT, '{table.name} is append-only: {change} is not"
                " allowed'); END"
            )
    connection.execute(workspace.insert().values(id=DEFAULT_WORKSPACE_ID, name="default"))
    connection.exec_driver_sql(f"PRAGMA user_version = {VERSION}")


def _upgrade(connection: Connection, path: Path, found: int) -> Path:
    """Save a copy, then bring the file to `VERSION`. Any failure leaves the file as it was."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    copy = path.with_name(f"{path.stem}-v{found}-{stamp}{path.suffix}")
    os.close(os.open(copy, os.O_CREAT | os.O_EXCL, 0o600))
    try:
        # From a second connection: SQLite refuses to copy from the one that holds the write lock.
        with closing(_connect(path)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
        for version in range(found, VERSION):
            for statement in UPGRADES[version]:
                connection.exec_driver_sql(statement)
        connection.exec_driver_sql(f"PRAGMA user_version = {VERSION}")
    except Exception as error:
        copy.unlink()
        raise CatalogError(
            f"Could not upgrade {path} from version {found} to {VERSION}, so it is unchanged and"
            f" the DataFoundry that wrote it can still use it. {error}"
        ) from error
    return copy
