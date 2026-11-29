"""The `analyze` use case: one AnalysisRun over a source's latest SchemaSnapshot.

Inference runs in memory; the run row and every result are inserted in one transaction at the
end (`.wayfinder/010-persistence.md`). A caught failure is recorded as a failed run, no results.
"""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from uuid import UUID, uuid4

from schema_archaeologist.application import events
from schema_archaeologist.application.catalog import Adapters
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.profiles import ColumnProfile
from schema_archaeologist.domain.runs import AnalysisRun, PhaseTiming, RunConfig, RunMetadata
from schema_archaeologist.domain.sources import DataSource

logger = logging.getLogger(__name__)


def algorithm_version() -> str:
    """The DataFoundry release version doubles as the algorithm version (ticket 014)."""
    return version("datafoundry-schema-archaeologist")


@dataclass
class _Phase:
    count_out: int = 0


class _Phases:
    """Times each phase once: the timings go into the run's metadata and into an event."""

    def __init__(self, log: logging.LoggerAdapter[logging.Logger]) -> None:
        self.timings: list[PhaseTiming] = []
        self._log = log

    @contextmanager
    def phase(self, name: str, count_in: int) -> Iterator[_Phase]:
        started = time.perf_counter()
        result = _Phase()
        yield result
        timing = PhaseTiming(
            name=name,
            duration_ms=round((time.perf_counter() - started) * 1000),
            count_in=count_in,
            count_out=result.count_out,
        )
        self.timings.append(timing)
        self._log.info(
            "Phase %s: %s in, %s out",
            name,
            count_in,
            result.count_out,
            extra={
                "event": events.PHASE_COMPLETED,
                "phase": name,
                **timing.model_dump(exclude={"name"}),
            },
        )


def analyze(
    adapters: Adapters,
    source: DataSource,
    password: str | None,
    *,
    trace_id: str,
    config: RunConfig | None = None,
) -> AnalysisRun:
    config = config or RunConfig()
    snapshot = adapters.snapshots.latest(source.id)
    if snapshot is None:
        raise CatalogError(
            f"No snapshot of {source.name!r}. Take one with `datafoundry snapshot take`."
        )

    run_id = uuid4()
    started_at = datetime.now(UTC)
    log = logging.LoggerAdapter(logger, {"run_id": str(run_id)}, merge_extra=True)
    log.info(
        "Started run %s on snapshot %s",
        run_id,
        snapshot.id,
        extra={
            "event": events.RUN_STARTED,
            "snapshot_id": str(snapshot.id),
            "source_name": source.name,
            "model_version": None,
        },
    )
    phases = _Phases(log)
    assets = snapshot.structure.assets

    def record(
        row_counts: dict[str, int] | None = None, error: Exception | None = None
    ) -> AnalysisRun:
        return AnalysisRun(
            id=run_id,
            snapshot_id=snapshot.id,
            status="completed" if error is None else "failed",
            started_at=started_at,
            finished_at=datetime.now(UTC),
            algorithm_version=algorithm_version(),
            config=config,
            metadata=RunMetadata(
                trace_id=trace_id, phases=tuple(phases.timings), row_counts=row_counts or {}
            ),
            error_class=None if error is None else type(error).__name__,
            error_message=None if error is None else str(error),
        )

    try:
        with phases.phase("read structure", count_in=len(assets)) as step:
            structure = adapters.reader.read(source, password)
            if structure.content_hash() != snapshot.content_hash:
                raise CatalogError(
                    f"The structure of {source.name!r} changed since snapshot {snapshot.id}. "
                    "Take a new snapshot first."
                )
            step.count_out = len(structure.assets)
        with (
            adapters.probe.open(source, password) as probe,
            phases.phase("profile", count_in=len(assets)) as step,
        ):
            asset_profiles = probe.profile(assets)
            step.count_out = sum(len(a.columns) for a in asset_profiles)
    except Exception as error:
        failed = record(error=error)
        adapters.runs.add(failed, [])
        log.info(
            "Run %s failed",
            run_id,
            extra={
                "event": events.RUN_FAILED,
                "error_class": failed.error_class,
                "error_message": failed.error_message,
            },
        )
        raise

    profiles: list[ColumnProfile] = [c for a in asset_profiles for c in a.columns]
    run = record(row_counts={a.asset: a.row_count for a in asset_profiles})
    with phases.phase("persist", count_in=len(profiles)) as step:
        adapters.runs.add(run, profiles)
        step.count_out = len(profiles)
    log.info(
        "Completed run %s",
        run_id,
        extra={
            "event": events.RUN_COMPLETED,
            "key_count": 0,
            "relationship_count": 0,
            "finding_count": 0,
        },
    )
    return run


def get_run(adapters: Adapters, run_id: UUID) -> AnalysisRun:
    run = adapters.runs.get(run_id)
    if run is None:
        raise CatalogError(f"No run with ID {run_id}.")
    return run
