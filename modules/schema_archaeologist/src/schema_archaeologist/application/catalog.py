"""Use cases for registering DataSources, taking SchemaSnapshots and diffing them."""

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from schema_archaeologist.application import events
from schema_archaeologist.application.ports import (
    DataProbe,
    DataSourceRepository,
    RunRepository,
    SchemaReader,
    SnapshotRepository,
    VerdictRepository,
)
from schema_archaeologist.domain.diff import diff_structures
from schema_archaeologist.domain.errors import CatalogError, ProductionSourceError
from schema_archaeologist.domain.scoring import ScoringModel
from schema_archaeologist.domain.sources import DataSource, is_source_name, new_data_source
from schema_archaeologist.domain.structure import SchemaSnapshot

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Adapters:
    """The wired ports. `schema_archaeologist.api` builds one."""

    sources: DataSourceRepository
    snapshots: SnapshotRepository
    reader: SchemaReader
    probe: DataProbe
    runs: RunRepository
    verdicts: VerdictRepository
    # The scoring model `analyze` uses unless its config names another, and its file hash.
    model: ScoringModel
    model_sha256: str


@dataclass(frozen=True)
class SnapshotResult:
    snapshot: SchemaSnapshot
    unchanged: bool


def add_source(
    adapters: Adapters,
    *,
    name: str,
    url: str,
    password_env: str | None = None,
    allow_remote: bool = False,
    production: bool = False,
) -> DataSource:
    source = new_data_source(
        id=uuid4(),
        name=name,
        url=url,
        password_env=password_env,
        added_at=datetime.now(UTC),
        allow_remote=allow_remote,
        production=production,
    )
    if adapters.sources.get_by_name(name) is not None:
        raise CatalogError(f"A source named {name!r} already exists.")
    adapters.sources.add(source)
    logger.info(
        "Added source %s",
        name,
        extra={
            "event": events.SOURCE_ADDED,
            "source_id": str(source.id),
            "source_name": name,
            "kind": source.kind.value,
            "production": production,
        },
    )
    return source


def mark_source(adapters: Adapters, name: str, *, production: bool) -> DataSource:
    """Set or clear the production flag of a registered DataSource."""
    source = get_source(adapters, name)
    adapters.sources.set_production(source.id, production)
    logger.info(
        "Marked source %s as %s",
        name,
        "production" if production else "not production",
        extra={
            "event": events.SOURCE_MARKED,
            "source_id": str(source.id),
            "source_name": name,
            "production": production,
        },
    )
    return source.model_copy(update={"production": production})


def get_source(adapters: Adapters, name: str) -> DataSource:
    source = adapters.sources.get_by_name(name)
    if source is None:
        # The message is logged, and a URL given in place of a name can hold a password.
        quoted = f"No source named {name!r}." if is_source_name(name) else "No source of that name."
        raise CatalogError(f"{quoted} Add it with `datafoundry source add`.")
    return source


def refuse_production(adapters: Adapters, source: DataSource) -> None:
    """Raise ProductionSourceError if the source is marked production. Reads the flag from the
    catalog again: `source` may have been fetched before it was marked."""
    if (adapters.sources.get(source.id) or source).production:
        raise ProductionSourceError(source.name)


def readable_source(adapters: Adapters, name: str) -> DataSource:
    """The DataSource to open. A module that connects to a registered source gets it here, not
    from `get_source`, so that one marked production is refused before any connection."""
    source = get_source(adapters, name)
    refuse_production(adapters, source)
    return source


def list_sources(adapters: Adapters) -> list[DataSource]:
    """Every DataSource, newest first."""
    return adapters.sources.list()


def take_snapshot(adapters: Adapters, source: DataSource, password: str | None) -> SnapshotResult:
    """Read the source's structure. An unchanged content hash returns the latest snapshot."""
    refuse_production(adapters, source)
    started = time.perf_counter()
    structure = adapters.reader.read(source, password)
    content_hash = structure.content_hash()

    latest = adapters.snapshots.latest(source.id)
    unchanged = latest is not None and latest.content_hash == content_hash
    if latest is not None and unchanged:
        snapshot = latest
    else:
        snapshot = SchemaSnapshot(
            id=uuid4(),
            data_source_id=source.id,
            taken_at=datetime.now(UTC),
            content_hash=content_hash,
            structure=structure,
        )
        adapters.snapshots.add(snapshot)

    logger.info(
        "Snapshot %s of %s is %s",
        snapshot.id,
        source.name,
        "unchanged" if unchanged else "new",
        extra={
            "event": events.SNAPSHOT_UNCHANGED if unchanged else events.SNAPSHOT_CREATED,
            "snapshot_id": str(snapshot.id),
            "source_name": source.name,
            "asset_count": len(structure.assets),
            "column_count": structure.column_count,
            "duration_ms": round((time.perf_counter() - started) * 1000),
        },
    )
    return SnapshotResult(snapshot=snapshot, unchanged=unchanged)


def get_snapshot(adapters: Adapters, snapshot_id: UUID) -> SchemaSnapshot:
    snapshot = adapters.snapshots.get(snapshot_id)
    if snapshot is None:
        raise CatalogError(f"No snapshot with ID {snapshot_id}.")
    return snapshot


def list_snapshots(adapters: Adapters, source: str | None = None) -> list[SchemaSnapshot]:
    """Every snapshot, or every one of the source with this name, newest first."""
    return adapters.snapshots.list(None if source is None else get_source(adapters, source).id)


def diff_snapshots(adapters: Adapters, old_id: UUID, new_id: UUID) -> tuple[str, ...]:
    old, new = get_snapshot(adapters, old_id), get_snapshot(adapters, new_id)
    return diff_structures(old.structure, new.structure)
