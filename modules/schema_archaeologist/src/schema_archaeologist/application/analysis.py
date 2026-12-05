"""The `analyze` use case: one AnalysisRun over a source's latest SchemaSnapshot.

Inference runs in memory; the run row and every result are inserted in one transaction at the
end (`.wayfinder/010-persistence.md`). A caught failure is recorded as a failed run, no results.
"""

import logging
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from uuid import UUID, uuid4

from schema_archaeologist.application import events
from schema_archaeologist.application.catalog import Adapters
from schema_archaeologist.application.ports import ProbeSession
from schema_archaeologist.domain import candidates
from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.claims import AssetRole, Claim, Finding, InferredRole
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.features import (
    FeatureContext,
    key_features,
    relationship_features,
)
from schema_archaeologist.domain.findings import (
    agreement_pairs,
    dependency_candidates,
    derive_findings,
    history_candidates,
)
from schema_archaeologist.domain.profiles import (
    AssetProfile,
    ColumnProfile,
    Containment,
    DataChecks,
    InclusionCandidate,
    KeyCheck,
)
from schema_archaeologist.domain.roles import label_roles
from schema_archaeologist.domain.runs import AnalysisRun, PhaseTiming, RunConfig, RunMetadata
from schema_archaeologist.domain.scoring import ScoredKey, ScoredRelationship, ScoringModel, score
from schema_archaeologist.domain.selection import Selection, select
from schema_archaeologist.domain.sources import DataSource
from schema_archaeologist.domain.structure import SnapshotStructure

logger = logging.getLogger(__name__)


def algorithm_version() -> str:
    """The DataFoundry release version doubles as the algorithm version (ticket 014)."""
    return version("datafoundry-schema-archaeologist")


@dataclass
class _Phase:
    count_out: int = 0


class Phases:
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


@dataclass(frozen=True)
class Inference:
    """What a run inferred, in memory until the persist phase."""

    asset_profiles: list[AssetProfile]
    keys: list[KeyCandidate]
    containments: list[Containment]

    def feature_context(self, structure: SnapshotStructure) -> FeatureContext:
        return FeatureContext.build(
            structure,
            {(c.asset, c.column): c for a in self.asset_profiles for c in a.columns},
            {a.asset: a.row_count for a in self.asset_profiles},
            self.keys,
            self.containments,
        )

    def key_references(self) -> Counter[tuple[str, tuple[str, ...]]]:
        return Counter(
            (c.candidate.referenced_asset, c.candidate.referenced_columns)
            for c in self.containments
        )


def infer(
    probe: ProbeSession,
    structure: SnapshotStructure,
    config: RunConfig,
    phases: "Phases",
) -> Inference:
    assets = structure.assets
    with phases.phase("profile", count_in=len(assets)) as step:
        asset_profiles = probe.profile(assets)
        step.count_out = sum(len(a.columns) for a in asset_profiles)
    profiles = {(c.asset, c.column): c for a in asset_profiles for c in a.columns}
    row_counts = {a.asset: a.row_count for a in asset_profiles}

    with phases.phase("generate candidates", count_in=len(candidates.tables(structure))) as step:
        keys = candidates.single_column_keys(structure, profiles, row_counts)
        for width in range(2, config.max_key_width + 1):
            to_check = candidates.composite_key_candidates(
                structure, profiles, row_counts, keys, width, config.max_composite_key_checks
            )
            checks = [probe.key_check(c.asset, c.columns) for c in to_check]
            keys += [KeyCandidate(asset=k.asset, columns=k.columns) for k in checks if k.is_unique]
        raw = candidates.relationship_candidates(structure, keys, config.max_composite_pairings)
        step.count_out = len(raw)

    with phases.phase("prune", count_in=len(raw)) as step:
        kept = candidates.prune(raw, profiles, row_counts, config.min_containment)
        step.count_out = len(kept)

    with phases.phase("probe containment", count_in=len(kept)) as step:
        containments = [c for c in probe.containment(kept) if c.holds(config.min_containment)]
        step.count_out = len(containments)
    # shortcut: leading Keys are added after containment, so no Relationship candidate
    # references one; generate them with the others if a benchmark needs such a reference.
    keys += candidates.leading_key_candidates(structure, profiles, keys, config.max_key_width)
    return Inference(asset_profiles=asset_profiles, keys=keys, containments=containments)


@dataclass(frozen=True)
class Scored:
    keys: list[ScoredKey]
    relationships: list[ScoredRelationship]


def score_inference(
    inference: Inference, structure: SnapshotStructure, model: ScoringModel, phases: "Phases"
) -> Scored:
    count = len(inference.keys) + len(inference.containments)
    with phases.phase("score", count_in=count) as step:
        context = inference.feature_context(structure)
        references = inference.key_references()
        keys = [
            ScoredKey(key=k, score=score(model.keys, key_features(context, k, references)))
            for k in inference.keys
        ]
        relationships = [
            ScoredRelationship(
                containment=c,
                score=score(model.relationships, relationship_features(context, c)),
            )
            for c in inference.containments
        ]
        step.count_out = len(keys) + len(relationships)
    return Scored(keys=keys, relationships=relationships)


def _select(
    scored: Scored, structure: SnapshotStructure, config: RunConfig, phases: Phases
) -> Selection:
    with phases.phase("select", count_in=len(scored.keys) + len(scored.relationships)) as step:
        selection = select(
            scored.keys,
            scored.relationships,
            structure,
            min_key_confidence=config.min_key_confidence,
            min_relationship_confidence=config.min_relationship_confidence,
        )
        step.count_out = len(selection.keys) + len(selection.relationships)
    return selection


def check_declared(
    probe: ProbeSession, structure: SnapshotStructure
) -> tuple[list[KeyCheck], list[Containment]]:
    """Each declared Key's uniqueness and each declared Relationship's containment, in the data."""
    declared_keys = {(k.asset, frozenset(k.columns)): k for k in structure.keys}.values()
    key_checks = [probe.key_check(k.asset, k.columns) for k in declared_keys]
    containments = probe.containment(
        [
            InclusionCandidate(
                dependent_asset=r.from_asset,
                dependent_columns=r.from_columns,
                referenced_asset=r.to_asset,
                referenced_columns=r.to_columns,
            )
            for r in structure.relationships
        ]
    )
    return key_checks, list(containments)


def gather_checks(
    probe: ProbeSession,
    selection: Selection,
    structure: SnapshotStructure,
    asset_profiles: list[AssetProfile],
) -> DataChecks:
    """The second look at the data that duplicated attributes, suspicious declared links,
    histories and denormalized columns need. Counts only."""
    parents = {(r.to_asset, r.to_columns) for r in structure.relationships}
    histories = [probe.history_check(*c) for c in history_candidates(structure, asset_profiles)]
    return DataChecks(
        parent_key_checks=tuple(probe.key_check(a, c) for a, c in sorted(parents)),
        agreements=tuple(
            a
            for link, pairs in agreement_pairs(selection, structure, asset_profiles)
            for a in probe.attribute_agreement(
                InclusionCandidate(
                    dependent_asset=link.dependent_asset,
                    dependent_columns=link.dependent_columns,
                    referenced_asset=link.referenced_asset,
                    referenced_columns=link.referenced_columns,
                ),
                pairs,
            )
        ),
        histories=tuple(h for h in histories if h is not None),
        dependencies=tuple(
            probe.dependencies(dependency_candidates(selection, structure, asset_profiles))
        ),
    )


def _reconcile_and_derive(
    probe: ProbeSession,
    selection: Selection,
    structure: SnapshotStructure,
    inference: Inference,
    phases: Phases,
) -> list[Finding]:
    """Inference ran blind; now check the declared Keys and Relationships against the data."""
    with phases.phase(
        "reconcile",
        count_in=len({(k.asset, frozenset(k.columns)) for k in structure.keys})
        + len(structure.relationships),
    ) as step:
        key_checks, containments = check_declared(probe, structure)
        step.count_out = sum(k.matches_declared for k in selection.keys) + sum(
            r.matches_declared for r in selection.relationships
        )
    with phases.phase(
        "derive Findings", count_in=len(selection.keys) + len(selection.relationships)
    ) as step:
        findings = derive_findings(
            selection,
            structure,
            key_checks,
            containments,
            inference.asset_profiles,
            gather_checks(probe, selection, structure, inference.asset_profiles),
        )
        step.count_out = len(findings)
    return findings


def _label_roles(
    selection: Selection, structure: SnapshotStructure, inference: Inference, phases: Phases
) -> list[InferredRole]:
    with phases.phase("label roles", count_in=len(candidates.tables(structure))) as step:
        roles = label_roles(
            structure, inference.asset_profiles, selection.keys, selection.relationships
        )
        step.count_out = len(roles)
    return roles


def analyze(
    adapters: Adapters,
    source: DataSource,
    password: str | None,
    *,
    trace_id: str,
    config: RunConfig | None = None,
) -> AnalysisRun:
    config = config or RunConfig(model=adapters.model, model_sha256=adapters.model_sha256)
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
            "model_version": config.model.version,
        },
    )
    phases = Phases(log)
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
        with adapters.probe.open(source, password) as probe:
            inference = infer(probe, snapshot.structure, config, phases)
            scored = score_inference(inference, snapshot.structure, config.model, phases)
            selection = _select(scored, snapshot.structure, config, phases)
            findings = _reconcile_and_derive(
                probe, selection, snapshot.structure, inference, phases
            )
        roles = _label_roles(selection, snapshot.structure, inference, phases)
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

    asset_profiles = inference.asset_profiles
    profiles: list[ColumnProfile] = [c for a in asset_profiles for c in a.columns]
    claims: list[Claim] = [*selection.keys, *selection.relationships, *findings, *roles]
    run = record(row_counts={a.asset: a.row_count for a in asset_profiles})
    with phases.phase("persist", count_in=len(profiles) + len(claims)) as step:
        adapters.runs.add(run, profiles, claims, data_source_id=source.id)
        step.count_out = len(profiles) + len(claims)
    log.info(
        "Completed run %s",
        run_id,
        extra={
            "event": events.RUN_COMPLETED,
            "key_count": len(selection.keys),
            "relationship_count": len(selection.relationships),
            "finding_count": len(findings),
            "role_count": len(roles),
        },
    )
    return run


def get_run(adapters: Adapters, run_id: UUID) -> AnalysisRun:
    run = adapters.runs.get(run_id)
    if run is None:
        raise CatalogError(f"No run with ID {run_id}.")
    return run


def get_claims(adapters: Adapters, run_id: UUID) -> list[Claim]:
    get_run(adapters, run_id)
    return adapters.runs.claims(run_id)


def list_runs(adapters: Adapters) -> list[AnalysisRun]:
    """Every run, newest first."""
    return adapters.runs.list()


def get_roles(adapters: Adapters, run_id: UUID) -> dict[str, AssetRole]:
    """Each table's role in a run, by qualified name (ticket 016)."""
    return {c.asset: c.role for c in get_claims(adapters, run_id) if isinstance(c, InferredRole)}
