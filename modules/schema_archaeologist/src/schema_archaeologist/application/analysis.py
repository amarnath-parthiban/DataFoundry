"""The `analyze` use case: one AnalysisRun over a source's latest SchemaSnapshot.

Inference runs in memory; the run row and every result are inserted in one transaction at the
end (`.wayfinder/010-persistence.md`). A caught failure is recorded as a failed run, no results.
"""

import logging
import time
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from uuid import UUID, uuid4

from ai import ModelUnavailableError
from schema_archaeologist.application import events
from schema_archaeologist.application.catalog import Adapters, refuse_production
from schema_archaeologist.application.ports import NarrationModel, ProbeSession
from schema_archaeologist.application.verdicts import judged_claims
from schema_archaeologist.domain import candidates
from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.claims import (
    AssetRole,
    Claim,
    Finding,
    InferredRelationship,
    InferredRole,
)
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.features import (
    FeatureContext,
    key_features,
    relationship_features,
)
from schema_archaeologist.domain.findings import (
    MAX_AGREEMENT_PAIRS,
    MAX_DEPENDENCY_CHECKS,
    agreement_pairs,
    dependency_candidates,
    derive_findings,
    history_candidates,
)
from schema_archaeologist.domain.narration import (
    PROMPT_VERSION,
    ClaimNarration,
    RunNarration,
    build_prompt,
    check,
)
from schema_archaeologist.domain.profiles import (
    AssetProfile,
    CheckCounts,
    ColumnProfile,
    Containment,
    DataChecks,
    InclusionCandidate,
    KeyCheck,
)
from schema_archaeologist.domain.roles import label_roles
from schema_archaeologist.domain.runs import (
    AnalysisRun,
    PhaseTiming,
    RunConfig,
    RunMetadata,
    UndecidedCounts,
)
from schema_archaeologist.domain.scoring import ScoredKey, ScoredRelationship, ScoringModel, score
from schema_archaeologist.domain.selection import Selection, select
from schema_archaeologist.domain.sources import DataSource
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.domain.undecided import undecided_claims
from schema_archaeologist.domain.verdicts import (
    candidate_subject,
    latest_by_identity,
    suppress_rejected,
)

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
    checks: dict[str, CheckCounts]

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
        key_checks = CheckCounts()
        for width in range(2, config.max_key_width + 1):
            to_check, capped = candidates.composite_key_candidates(
                structure, profiles, row_counts, keys, width, config.max_composite_key_checks
            )
            keys += [c for c in to_check if probe.is_key(c.asset, c.columns)]
            key_checks = CheckCounts(
                checked=key_checks.checked + len(to_check), capped=key_checks.capped + capped
            )
        raw, capped = candidates.relationship_candidates(
            structure, keys, config.max_composite_pairings
        )
        step.count_out = len(raw)

    with phases.phase("prune", count_in=len(raw)) as step:
        kept = candidates.prune(raw, profiles, row_counts, config.min_containment)
        step.count_out = len(kept)

    with phases.phase("probe containment", count_in=len(kept)) as step:
        # Single-column candidates and every composite's column pairs first: the pairs can
        # prove a composite fails without probing its tuples, the costly part (issue #42).
        single = [c for c in kept if len(c.dependent_columns) == 1]
        pairs = list(dict.fromkeys(single + [p for c in kept for p in candidates.column_pairs(c)]))
        probed = dict(zip(pairs, probe.containment(pairs), strict=True))
        composite = [
            c
            for c in kept
            if c not in probed
            and not candidates.fails_by_pairs(
                c, probed, profiles, row_counts, config.min_containment
            )
        ]
        probed |= dict(zip(composite, probe.containment(composite), strict=True))
        containments = [
            probed[c] for c in kept if c in probed and probed[c].holds(config.min_containment)
        ]
        step.count_out = len(containments)
    # shortcut: leading Keys are added after containment, so no Relationship candidate
    # references one; generate them with the others if a benchmark needs such a reference.
    keys += candidates.leading_key_candidates(structure, profiles, keys, config.max_key_width)
    # A candidate that was not probed was ruled out by the profiles or by its column pairs.
    errors = (probed[c].error if c in probed else None for c in raw)
    return Inference(
        asset_profiles=asset_profiles,
        keys=keys,
        containments=containments,
        checks={"composite_key": key_checks, "relationship": CheckCounts.of(errors, capped)},
    )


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


def _apply_verdicts(
    adapters: Adapters, data_source_id: UUID, scored: Scored, config: RunConfig
) -> tuple[Scored, RunConfig, set[tuple[object, ...]]]:
    """Lower the candidates whose latest Verdict in the DataSource is a reject (ticket 017),
    and record the Verdicts that did so in the run's config. The model is untouched. Also
    returns every rejected subject, so that none comes back as an undecided claim."""
    subjects = {*map(candidate_subject, scored.keys), *map(candidate_subject, scored.relationships)}
    # Each Verdict with the claim it judged, which suppression matches by exact names.
    judged = judged_claims(adapters, adapters.verdicts.for_source(data_source_id), subjects)
    keys, on_keys = suppress_rejected(scored.keys, judged, config.min_key_confidence)
    relationships, on_links = suppress_rejected(
        scored.relationships, judged, config.min_relationship_confidence
    )
    verdict_ids = tuple(dict.fromkeys([*on_keys, *on_links]))
    latest = latest_by_identity(judged)
    return (
        Scored(keys=keys, relationships=relationships),
        config.model_copy(update={"verdict_ids": verdict_ids}),
        {subject for subject, verdict in latest.items() if verdict.decision == "reject"},
    )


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
    links = agreement_pairs(selection, structure, asset_profiles)
    agreements = [
        a
        for link, pairs in links
        for a in probe.attribute_agreement(
            InclusionCandidate(
                dependent_asset=link.dependent_asset,
                dependent_columns=link.dependent_columns,
                referenced_asset=link.referenced_asset,
                referenced_columns=link.referenced_columns,
            ),
            pairs[:MAX_AGREEMENT_PAIRS],
        )
    ]
    to_check = dependency_candidates(selection, structure, asset_profiles)
    dependencies = probe.dependencies(to_check[:MAX_DEPENDENCY_CHECKS])
    return DataChecks(
        parent_key_checks=tuple(probe.key_check(a, c) for a, c in sorted(parents)),
        agreements=tuple(agreements),
        histories=tuple(histories),
        dependencies=tuple(dependencies),
        counts={
            "attribute_agreement": CheckCounts.of(
                (a.error for a in agreements), sum(len(p) for _, p in links) - len(agreements)
            ),
            "history": CheckCounts.of(h.error for h in histories),
            "dependency": CheckCounts.of(
                (d.error for d in dependencies), len(to_check) - len(dependencies)
            ),
        },
    )


def _reconcile_and_derive(
    probe: ProbeSession,
    selection: Selection,
    structure: SnapshotStructure,
    inference: Inference,
    phases: Phases,
) -> tuple[list[Finding], dict[str, CheckCounts]]:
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
        checks = gather_checks(probe, selection, structure, inference.asset_profiles)
        findings = derive_findings(
            selection,
            structure,
            key_checks,
            containments,
            inference.asset_profiles,
            checks,
        )
        step.count_out = len(findings)
    return findings, checks.counts


def _label_roles(
    selection: Selection, structure: SnapshotStructure, inference: Inference, phases: Phases
) -> list[InferredRole]:
    with phases.phase("label roles", count_in=len(candidates.tables(structure))) as step:
        roles = label_roles(
            structure, inference.asset_profiles, selection.keys, selection.relationships
        )
        step.count_out = len(roles)
    return roles


def _narrate(
    relationships: Sequence[InferredRelationship],
    narrator: NarrationModel,
    phases: Phases,
    log: logging.LoggerAdapter[logging.Logger],
) -> RunNarration | None:
    """Ask the model to explain each selected Relationship and check each answer (ticket 018).
    With the model unavailable the run goes on without a Narration (rule 11). After one timeout
    the rest are not asked, so a stuck model costs one timeout, not one per Relationship."""
    if not relationships:
        return None
    narrated: list[ClaimNarration] = []
    try:
        with phases.phase("narrate", count_in=len(relationships)) as step:
            for relationship in relationships:
                if narrated and narrated[-1].failure == "timeout":
                    narrated.append(
                        ClaimNarration(
                            claim_id=relationship.id,
                            valid=False,
                            failure="timeout",
                            detail="not asked: an earlier answer timed out",
                            latency_ms=0,
                        )
                    )
                    continue
                prompt = build_prompt(relationship)
                reply = narrator.answer(prompt)
                checked = check(prompt, reply.text)
                narrated.append(
                    ClaimNarration(
                        claim_id=relationship.id,
                        valid=checked.valid,
                        text=checked.text,
                        failure=checked.failure,
                        detail=checked.detail,
                        latency_ms=reply.latency_ms,
                        prompt_tokens=reply.prompt_tokens,
                        response_tokens=reply.response_tokens,
                    )
                )
            step.count_out = sum(n.valid for n in narrated)
    except ModelUnavailableError as error:
        log.warning(
            "Narration skipped: %s",
            error,
            extra={"event": events.NARRATION_FAILED, "reason": "model_unavailable"},
        )
        return None
    narration = RunNarration(
        model=reply.model,
        model_digest=reply.digest,
        prompt_version=PROMPT_VERSION,
        temperature=narrator.temperature,
        claims=tuple(narrated),
    )
    log.info(
        "Narrated %s of %s Relationships validly",
        step.count_out,
        len(narrated),
        extra={
            "event": events.NARRATION_COMPLETED,
            "model": narration.model,
            "model_digest": narration.model_digest,
            "prompt_version": PROMPT_VERSION,
            "claim_count": len(narrated),
            "valid_count": step.count_out,
            "failures": dict(Counter(n.failure for n in narrated if n.failure is not None)),
            "latency_ms": sum(n.latency_ms for n in narrated),
        },
    )
    return narration


def analyze(
    adapters: Adapters,
    source: DataSource,
    password: str | None,
    *,
    trace_id: str,
    code_commit: str | None = None,
    config: RunConfig | None = None,
    narrator: NarrationModel | None = None,
    store_values: bool = True,
) -> AnalysisRun:
    """With a `narrator`, each selected Relationship is explained in plain language and the
    checked Narrations are kept in the run's metadata; nothing else depends on them. Without
    `store_values` the claims are the same, but no value read from the source is stored or
    logged: not the profiles' minimum and maximum, nor an error's text (MD-10)."""
    refuse_production(adapters, source)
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
        config: RunConfig,
        row_counts: dict[str, int] | None = None,
        error: Exception | None = None,
        narration: RunNarration | None = None,
        checks: dict[str, CheckCounts] | None = None,
        undecided: UndecidedCounts | None = None,
        message: str | None = None,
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
                trace_id=trace_id,
                code_commit=code_commit,
                phases=tuple(phases.timings),
                row_counts=row_counts or {},
                narration=narration,
                checks=checks,
                undecided=undecided,
                values_stored=store_values,
            ),
            error_class=None if error is None else type(error).__name__,
            error_message=message,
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
            scored, config, rejected = _apply_verdicts(adapters, source.id, scored, config)
            selection = _select(scored, snapshot.structure, config, phases)
            findings, second_look = _reconcile_and_derive(
                probe, selection, snapshot.structure, inference, phases
            )
        roles = _label_roles(selection, snapshot.structure, inference, phases)
        undecided, undecided_counts = undecided_claims(
            scored.keys, scored.relationships, selection, snapshot.structure, config, rejected
        )
    except Exception as error:
        shown = error
        if not store_values and not isinstance(error, CatalogError):
            shown = CatalogError(
                f"{type(error).__name__} while analyzing {source.name!r}. Its text can quote a"
                " value, so --no-values leaves it out; run without it to see the text."
            )
        failed = record(config, error=error, message=str(shown))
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
        if shown is not error:
            raise shown from None  # the log's traceback must not print the original
        raise

    asset_profiles = inference.asset_profiles
    profiles: list[ColumnProfile] = [c for a in asset_profiles for c in a.columns]
    if not store_values:
        profiles = [p.model_copy(update={"min_value": None, "max_value": None}) for p in profiles]
    claims: list[Claim] = [
        *selection.keys,
        *selection.relationships,
        *findings,
        *roles,
        *undecided,
    ]
    narration = (
        None if narrator is None else _narrate(selection.relationships, narrator, phases, log)
    )
    run = record(
        config,
        row_counts={a.asset: a.row_count for a in asset_profiles},
        narration=narration,
        checks={**inference.checks, **second_look},
        undecided=undecided_counts,
    )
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
            "undecided_count": len(undecided),
            "verdicts_applied": len(config.verdict_ids),
        },
    )
    return run


def get_run(adapters: Adapters, run_id: UUID) -> AnalysisRun:
    run = adapters.runs.get(run_id)
    if run is None:
        raise CatalogError(f"No run with ID {run_id}.")
    return run


def get_claims(adapters: Adapters, run_id: UUID) -> list[Claim]:
    """The run's selected claims; its undecided ones are in the report."""
    get_run(adapters, run_id)
    return adapters.runs.claims(run_id)


def list_runs(adapters: Adapters) -> list[AnalysisRun]:
    """Every run, newest first."""
    return adapters.runs.list()


def get_roles(adapters: Adapters, run_id: UUID) -> dict[str, AssetRole]:
    """Each table's role in a run, by qualified name (ticket 016)."""
    return {c.asset: c.role for c in get_claims(adapters, run_id) if isinstance(c, InferredRole)}
