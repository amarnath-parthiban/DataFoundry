"""The `generate` use case: read the source, generate, check integrity, write (tickets 101-108).

Events carry IDs, counts and timings only, never values (ADR 0008).
"""

import logging
import math
import re
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from uuid import UUID

from data_mirage.application import events
from data_mirage.application.ports import (
    Catalog,
    DatasetRepository,
    DatasetWriter,
    Generator,
    ValueReader,
)
from data_mirage.domain.charts import chart
from data_mirage.domain.fidelity import measure
from data_mirage.domain.generation import (
    GenerationError,
    IntegrityError,
    generate,
    scale_of,
    table_rules,
)
from data_mirage.domain.integrity import check_integrity
from data_mirage.domain.model import SERIES_PATTERN, GenerationConfig, SyntheticDataset
from data_mirage.domain.privacy import audit

logger = logging.getLogger(__name__)


def data_mirage_version() -> str:
    return version("datafoundry-data-mirage")


@dataclass(frozen=True)
class Generation:
    dataset: SyntheticDataset
    target: str  # a path, or a PostgreSQL URL without a password
    record_path: Path
    phase_ms: dict[str, int]  # each phase's duration, in the order they ran (issue 65)


def generate_dataset(
    *,
    catalog: Catalog,
    reader: ValueReader,
    generator: Generator,
    writer: DatasetWriter,
    datasets: DatasetRepository,
    dataset_id: UUID,
    run_id: UUID,
    password_of: Callable[[str | None], str | None],
    config: GenerationConfig,
    target: str,
    record_path: Path,
    trace_id: str,
    code_commit: str | None = None,
    keep: Collection[str] = (),
    series: str | None = None,
    with_baseline: bool = True,
) -> Generation:
    """Generate a SyntheticDataset from an AnalysisRun into new output at `target`, its JSON
    record at `record_path`, and its stored record. The tables `keep` names keep the source's
    row count at any scale; the record's config holds every table's rule (issue 57). With
    `series`, it is that series' next DatasetVersion, whose parent is the series' latest
    (ticket 110). Without `with_baseline` the same rows are written, and the record's
    `baseline_fidelity` is None."""
    if series is not None and not re.fullmatch(SERIES_PATTERN, series):
        raise GenerationError(
            "A series name is 1-63 letters, digits, '_', '.' or '-',"
            " starting with a letter or digit."
        )
    if record_path.exists():
        raise GenerationError(f"{record_path} already exists; datasets are never overwritten.")
    logger.info(
        "Generating dataset %s from run %s",
        dataset_id,
        run_id,
        extra={
            "event": events.GENERATION_STARTED,
            "dataset_id": str(dataset_id),
            "run_id": str(run_id),
            "seed": config.seed,
            "scale": config.scale,
        },
    )
    started = last = time.perf_counter()
    phase_ms: dict[str, int] = {}

    def lap(phase: str) -> None:
        nonlocal last
        now = time.perf_counter()
        phase_ms[phase] = round((now - last) * 1000)
        last = now

    try:
        source, blueprint = catalog.load(run_id)
        _latest(
            datasets, series, source.name
        )  # refuse another source's series before the slow part
        config = config.model_copy(update={"table_rules": table_rules(blueprint, keep)})
        writer.check(target, source)  # before the slow part
        with reader.open(source, password_of(source.password_env)) as session:
            data = {table.name: session.read(table) for table in blueprint.tables}
        lap("read")
        planned = sum(t.rows * scale_of(config, name) for name, t in data.items())
        if not math.isfinite(planned) or planned > config.max_rows:
            raise GenerationError(
                f"The copy would have about {planned:,.0f} rows, over the limit of"
                f" {config.max_rows:,}; lower --scale or raise --max-rows."
            )
        # The baseline is always the built-in one (ticket 105), fitted and measured only; its
        # rows are never written (ticket 103). It goes first, so its rows are gone before the
        # copy's are made (issue 65).
        baseline_fidelity = None
        if with_baseline:
            baseline = config.model_copy(update={"generator": "independent_marginals"})
            baseline_fidelity = measure(
                baseline.generator, data, generate(blueprint, data, baseline)
            )
            lap("baseline")
        generated = generator(blueprint, data, config)
        lap("generate")
        fidelity = measure(config.generator, data, generated)
        lap("fidelity")
        checks = check_integrity(
            {t.name: t for t in generated.tables}, generated.keys, generated.relationships
        )
        lap("integrity")
        privacy_risk = audit(data, generated, config)  # reported, never blocking (ticket 104)
        lap("privacy")
        charts = chart(data, generated, config)
        lap("charts")
        broken = [c for c in checks if c.violations]
        if broken:
            raise IntegrityError(
                "Generated data breaks "
                + "; ".join(f"{c.subject} ({c.violations} {c.kind})" for c in broken)
                + ". This is a bug in Data Mirage."
            )
        sha256 = writer.write_data(
            target,
            generated.tables,
            generated.summaries,
            blueprint,
            generated.keys,
            generated.relationships,
        )
        lap("write")
        dataset = SyntheticDataset(
            id=dataset_id,
            analysis_run_id=run_id,
            data_source=source.name,
            created_at=datetime.now(UTC),
            trace_id=trace_id,
            data_mirage_version=data_mirage_version(),
            code_commit=code_commit,
            config=config,
            sha256=sha256,
            tables=generated.summaries,
            keys=generated.keys,
            relationships=generated.relationships,
            checks=checks,
            fidelity=fidelity,
            baseline_fidelity=baseline_fidelity,
            privacy_risk=privacy_risk,
            charts=charts,
            series=series,
            # Looked up again here, not at the start: a run that overlaps this one may have
            # stored a version since, and the parent is the latest when this record is stored.
            parent_id=_latest(datasets, series, source.name),
        )
        writer.write_record(record_path, dataset)
        datasets.add(dataset)  # last, so a stored record always has its file (ticket 108)
        lap("record")
    except Exception as error:
        logger.warning(
            "Generation failed",
            extra={
                "event": events.GENERATION_FAILED,
                "dataset_id": str(dataset_id),
                "error_class": type(error).__name__,
            },
        )
        raise
    logger.info(
        "Generated dataset %s",
        dataset_id,
        extra={
            "event": events.GENERATION_COMPLETED,
            "dataset_id": str(dataset_id),
            "table_count": len(generated.tables),
            "row_count": sum(t.rows for t in generated.summaries),
            "privacy_warning_count": len(dataset.privacy_risk.warnings),
            "duration_ms": round((time.perf_counter() - started) * 1000),
            "phase_ms": phase_ms,
        },
    )
    return Generation(dataset=dataset, target=target, record_path=record_path, phase_ms=phase_ms)


def _latest(datasets: DatasetRepository, series: str | None, source: str) -> UUID | None:
    """The series' latest version, the parent of the next; None outside a series or for its
    first version. A series holds one source's datasets."""
    if series is None:
        return None
    latest = next(iter(datasets.list(series=series)), None)
    if latest is None:
        return None
    if latest.data_source != source:
        raise GenerationError(
            f"Series {series!r} holds datasets of source {latest.data_source!r}, not {source!r}."
        )
    return latest.id
