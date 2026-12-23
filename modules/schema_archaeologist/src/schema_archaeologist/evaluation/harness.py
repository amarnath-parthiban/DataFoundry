"""The `eval` harness: leave-one-database-out training and scoring on the benchmarks (ticket 008).

Inference runs once per stripped benchmark; it does not depend on the scoring model. Each
database is then scored by a fold model fit on every other database, so no database is
scored by a model trained on it. Metrics are exact-match, after joint selection, per database
and pooled. Calibration is over every scored Relationship candidate in the held-out folds.

On PostgreSQL each database also has a dirty variant (evaluation/dirty.py), scored by the same
fold model as its clean copy: Relationship recall under dirt, orphaned-values Findings against
the injected set, dead-column Findings against the injected column, and whether the one
violated declaration is reported. The ablation refits the
folds with one feature left out at a time and reports the change in Relationship F1 and ECE.
"""

import hashlib
import logging
import time
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict

from report_kit.decisions import RateDecision, decide, wilson
from schema_archaeologist.application import events
from schema_archaeologist.application.analysis import (
    Phases,
    Scored,
    algorithm_version,
    gather_checks,
    score_inference,
)
from schema_archaeologist.domain import candidates
from schema_archaeologist.domain.claims import (
    ROLES,
    AssetRole,
    Finding,
    InferredKey,
    InferredRelationship,
)
from schema_archaeologist.domain.features import KEY_FEATURES, RELATIONSHIP_FEATURES
from schema_archaeologist.domain.findings import dead_columns, derive_findings
from schema_archaeologist.domain.names import tokens
from schema_archaeologist.domain.profiles import AssetProfile, Containment, InclusionCandidate
from schema_archaeologist.domain.roles import label_roles, role_features
from schema_archaeologist.domain.runs import RunConfig
from schema_archaeologist.domain.scoring import ScoredRelationship, ScoringModel
from schema_archaeologist.domain.selection import Selection, select
from schema_archaeologist.domain.structure import DeclaredRelationship, SnapshotStructure
from schema_archaeologist.domain.undecided import undecided_claims
from schema_archaeologist.evaluation import training
from schema_archaeologist.evaluation.benchmarks import (
    Benchmark,
    PreparedDatabase,
    load_benchmark,
    local_copies,
    prepare,
)
from schema_archaeologist.evaluation.dirty import DirtyDatabase, DirtyManifest, prepare_dirty
from schema_archaeologist.evaluation.metrics import (
    KeyId,
    RelationshipId,
    Score,
    key_id,
    relationship_id,
    score_keys,
    score_relationships,
    score_roles,
)
from schema_archaeologist.evaluation.postgres import prepare_postgres, prepare_sqlite_copy
from schema_archaeologist.infrastructure.models import load_model
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe
from schema_archaeologist.infrastructure.report import write_evaluation_page

logger = logging.getLogger(__name__)
# The ablation refits and rescores every fold once per feature: its phases are not logged.
_quiet = logging.getLogger(f"{__name__}.ablation")
_quiet.setLevel(logging.WARNING)

FailureClass = Literal[
    "coincidental overlap",
    "naming mismatch",
    "PK-to-PK",
    "transitive",
    "composite missed",
    "dirty data",
    "unclassified",
]
BASELINES = ("naming convention", "containment only")
ROLE_METHODS = ("rules", "classifier", "name only")
# Below this name similarity, a candidate's names gave it no support.
_WEAK_NAME = 0.5
_BASELINE_CONTAINMENT = 0.9
_TOO_FEW = "Leave-one-database-out needs at least two benchmarks."


# The pass bar's rates (ticket 008).
RELATIONSHIP_RECALL_BAR = 0.85
PRECISION_BAR = 0.80
KEY_RECALL_BAR = 0.85


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Miss(_Frozen):
    claim: Literal["key", "relationship"]
    error: Literal["false positive", "false negative"]
    subject: str
    failure_class: FailureClass


class ShownRecall(_Frozen):
    """Recall among the claims a person is shown, selected and undecided, beside recall among
    the selected ones, over all databases with 95% Wilson intervals. No bar depends on it."""

    kind: Literal["Key", "Relationship"]
    actual: int  # the true Keys or Relationships
    selected: float
    selected_interval: tuple[float, float]
    shown: float
    shown_interval: tuple[float, float]

    def __str__(self) -> str:
        def rate(value: float, interval: tuple[float, float]) -> str:
            return f"{value:.3f} ({interval[0]:.3f} to {interval[1]:.3f})"

        return (
            f"{self.kind} recall over {self.actual}: selected "
            f"{rate(self.selected, self.selected_interval)}, with undecided claims "
            f"{rate(self.shown, self.shown_interval)}"
        )


class RoleMiss(_Frozen):
    """A table the role rules got wrong; `predicted` is None for a table they did not see."""

    asset: str
    expected: AssetRole
    predicted: AssetRole | None


class DatabaseResult(_Frozen):
    database: str
    engine: str = "sqlite"
    stripped_sha256: str
    ground_truth_sha256: str
    latency_ms: int
    keys: Score
    relationships: Score
    baselines: dict[str, Score]
    misses: tuple[Miss, ...]
    fold_model_version: str
    # Per method in ROLE_METHODS, per role (ticket 016).
    roles: dict[str, dict[str, Score]] = {}
    role_misses: tuple[RoleMiss, ...] = ()
    # The scores with undecided claims added to the selected ones, and how many were added.
    # None in records written before undecided claims were kept.
    shown_keys: Score | None = None
    shown_relationships: Score | None = None
    undecided: int | None = None


class ReliabilityBin(_Frozen):
    lower: float
    upper: float
    count: int
    mean_confidence: float
    positive_rate: float


class Calibration(_Frozen):
    count: int
    ece: float
    brier: float
    bins: tuple[ReliabilityBin, ...]
    # Beside the bar's ECE, which most candidates' near-zero scores dominate; None in reports
    # written before these existed.
    zero_scorer_ece: float | None = None  # the ECE of a scorer that always answers 0
    middle_count: int | None = None  # candidates scored from 0.1 to 0.9
    middle_ece: float | None = None  # the ECE over those
    brier_skill: float | None = None  # against always answering the base rate; 0 is no better


class Check(_Frozen):
    name: str
    threshold: float
    actual: float
    passed: bool
    at_most: bool = False  # the actual must be at most the threshold (ECE), not at least


class DirtyResult(_Frozen):
    """A database's dirty variant, scored by the fold model that scored its clean copy."""

    database: str
    dirty_sha256: str
    manifest: DirtyManifest
    relationships: Score
    orphan_findings: Score  # orphaned-values Findings against the orphaned set
    # Dead-column Findings against the injected one; one also on the clean copy is neutral.
    dead_column_findings: Score
    # The issue #39 kinds, each against its injected fault; the same neutral rule.
    finding_kinds: dict[str, Score] = {}
    violated_declaration_found: bool
    misses: tuple[Miss, ...]


class AblationRow(_Frozen):
    """Pooled Relationship F1 and ECE with one feature left out of every fold model."""

    feature: str
    model: Literal["key", "relationship"]
    relationship_f1: float
    ece: float
    delta_relationship_f1: float  # against the full model; negative means the feature helps
    delta_ece: float  # positive means calibration is worse without it


class EvaluationReport(_Frozen):
    schema_version: Literal[2] = 2
    id: UUID
    trace_id: str
    started_at: datetime
    algorithm_version: str
    # As on RunMetadata; None in records from before it was kept.
    code_commit: str | None = None
    config: RunConfig  # the shipped model's config; each fold swaps in its own model
    databases: tuple[DatabaseResult, ...]
    pooled_keys: Score
    pooled_relationships: Score
    pooled_baselines: dict[str, Score]
    calibration: Calibration
    pass_bar: tuple[Check, ...]
    # Each rate's interval against its bar; empty in records written before it existed.
    decisions: tuple[RateDecision, ...] = ()
    passed: bool
    fold_models: dict[str, ScoringModel]
    # Fit on every database: what a release ships (ticket 011). Never scored here.
    model: ScoringModel
    dirty: tuple[DirtyResult, ...] = ()
    pooled_dirty_relationships: Score | None = None
    pooled_orphan_findings: Score | None = None
    pooled_dead_column_findings: Score | None = None
    pooled_finding_kinds: dict[str, Score] = {}
    ablation: tuple[AblationRow, ...] = ()
    pooled_roles: dict[str, dict[str, Score]] = {}
    # Empty in records written before undecided claims were kept.
    shown_recall: tuple[ShownRecall, ...] = ()


class HoldoutReport(_Frozen):
    """The sealed holdout, scored once by the shipped model (ticket 008). Reported apart from
    the leave-one-database-out numbers, and never fed back into the model."""

    schema_version: Literal[1] = 1
    id: UUID
    trace_id: str
    started_at: datetime
    algorithm_version: str
    # As on RunMetadata; None in records from before it was kept.
    code_commit: str | None = None
    model_version: str
    model_sha256: str
    trained_on: tuple[str, ...]
    result: DatabaseResult
    calibration: Calibration


class EvaluationError(Exception):
    """The benchmarks given cannot be evaluated, for example fewer than two of them."""


def _describe_key(key: KeyId) -> str:
    return f"{key[0]} ({', '.join(sorted(key[1]))})"


def _describe_link(link: RelationshipId) -> str:
    pairs = sorted(link[2])
    left = ", ".join(d for d, _ in pairs)
    right = ", ".join(r for _, r in pairs)
    return f"{link[0]} ({left}) -> {link[1]} ({right})"


def _link_id(scored: ScoredRelationship) -> RelationshipId:
    c = scored.containment.candidate
    return relationship_id(
        c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns
    )


def naming_baseline(collected: training.Collected) -> set[RelationshipId]:
    """SchemaSpy-style: a single column whose name matches a Key column's name, or the Key's
    table name followed by it, with a compatible type."""
    predicted = set()
    # Single-column only, so composite Keys need no pairings.
    found, _ = candidates.relationship_candidates(
        collected.structure, collected.inference.keys, max_pairings=0
    )
    for c in found:
        if len(c.dependent_columns) != 1 or c.dependent_asset == c.referenced_asset:
            continue
        dependent = tokens(c.dependent_columns[0])
        referenced = tokens(c.referenced_columns[0])
        table = tokens(c.referenced_asset.partition(".")[2])
        if dependent in (referenced, table + referenced):
            predicted.add(relationship_id(*_parts(c)))
    return predicted


def containment_baseline(collected: training.Collected) -> list[RelationshipId]:
    """Every candidate with a containment ratio of at least 0.9, with no scoring (ticket 008).
    Inference also keeps candidates with a single missing value; the baseline does not."""
    return [
        _link_id_of(c)
        for c in collected.inference.containments
        if c.ratio is not None and c.ratio >= _BASELINE_CONTAINMENT
    ]


# Generic naming conventions, not words picked from the benchmarks' own table names.
_FACT_WORDS = ("order", "invoice", "line", "item", "detail", "payment", "transaction")
_LOOKUP_WORDS = ("type", "categor", "status", "code", "reason", "country", "currency", "language")


def name_roles(structure: SnapshotStructure) -> dict[str, AssetRole]:
    """The name-only baseline (ticket 016): `history` in the name, then two other tables' names
    in it (a junction), then a word for a transaction, then a word for a code list; otherwise
    an entity."""
    names = {
        a.qualified_name: a.qualified_name.partition(".")[2].lower()
        for a in candidates.tables(structure)
    }
    roles: dict[str, AssetRole] = {}
    for asset, name in names.items():
        others = {n.removesuffix("s") for a, n in names.items() if a != asset}
        if "history" in name:
            roles[asset] = "history"
        elif sum(other in name for other in others) >= 2:
            roles[asset] = "junction"
        elif any(word in name for word in _FACT_WORDS):
            roles[asset] = "fact"
        elif any(word in name for word in _LOOKUP_WORDS):
            roles[asset] = "lookup"
        else:
            roles[asset] = "entity"
    return roles


def _role_features(
    collected: training.Collected, selection: Selection
) -> dict[str, dict[str, float]]:
    row_counts = {a.asset: a.row_count for a in collected.inference.asset_profiles}
    return role_features(collected.structure, row_counts, selection.keys, selection.relationships)


def _role_scores(
    benchmarks: Sequence[Benchmark],
    collected: Sequence[training.Collected],
    held_out: int,
    selection: Selection,
    model: ScoringModel,
    config: RunConfig,
) -> tuple[dict[str, dict[str, Score]], list[RoleMiss]]:
    """Per role, the rules, the classifier and the name-only baseline on the held-out database,
    and the rules' misses. The classifier is fit on the other databases' roles, with features
    from their Keys and Relationships under this fold's model, which never saw the held-out
    database."""
    benchmark, mine = benchmarks[held_out], collected[held_out]
    quiet = Phases(logging.LoggerAdapter(_quiet, {}, merge_extra=True))
    examples = []
    for index, (other, theirs) in enumerate(zip(benchmarks, collected, strict=True)):
        labels = {t.asset: t.role for t in other.roles.roles}
        if index == held_out or not labels:
            continue
        features = _role_features(theirs, _score_and_select(theirs, model, config, quiet)[1])
        examples += [(f, labels[a]) for a, f in features.items() if a in labels]
    features = _role_features(mine, selection)
    classified: dict[str, str] = {}
    if len({role for _, role in examples}) >= 2:
        classified = training.classify_roles(examples, features)
    rules = {
        r.asset: r.role
        for r in label_roles(
            mine.structure, mine.inference.asset_profiles, selection.keys, selection.relationships
        )
    }
    truth = benchmark.roles
    misses = [
        RoleMiss(asset=t.asset, expected=t.role, predicted=rules.get(t.asset))
        for t in truth.roles
        if rules.get(t.asset) != t.role
    ]
    return {
        "rules": score_roles(rules, truth),
        "classifier": score_roles(classified, truth),
        "name only": score_roles(name_roles(mine.structure), truth),
    }, misses


def _parts(c: InclusionCandidate) -> tuple[str, tuple[str, ...], str, tuple[str, ...]]:
    return c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns


def _classify_link(
    link: RelationshipId,
    error: Literal["false positive", "false negative"],
    benchmark: Benchmark,
    name_similarity: dict[RelationshipId, float],
    injected: Collection[RelationshipId] = (),
) -> FailureClass:
    truth = benchmark.ground_truth
    if error == "false negative":
        if link in injected:
            return "dirty data"
        if len(link[2]) > 1:
            return "composite missed"
        if link in name_similarity and name_similarity[link] < _WEAK_NAME:
            return "naming mismatch"
        return "unclassified"
    dependent = {d for d, _ in link[2]}
    if key_id(link[0], dependent) in {key_id(k.asset, k.columns) for k in truth.keys}:
        return "PK-to-PK"
    edges = {
        (r.from_asset, frozenset(r.from_columns), r.to_asset, frozenset(r.to_columns))
        for r in truth.relationships
    }
    referenced = {r for _, r in link[2]}
    for start, cols, middle, middle_cols in edges:
        if (start, cols) == (link[0], frozenset(dependent)) and any(
            e[0] == middle
            and e[1] == middle_cols
            and (e[2], e[3]) == (link[1], frozenset(referenced))
            for e in edges
        ):
            return "transitive"
    if name_similarity.get(link, 0.0) < _WEAK_NAME:
        return "coincidental overlap"
    return "unclassified"


def _calibration(pairs: Sequence[tuple[float, bool]], bins: int = 10) -> Calibration:
    rows = []
    ece = 0.0
    for i in range(bins):
        lower, upper = i / bins, (i + 1) / bins
        inside = [(p, y) for p, y in pairs if lower <= p < upper or (i == bins - 1 and p == upper)]
        if inside:
            mean = sum(p for p, _ in inside) / len(inside)
            rate = sum(y for _, y in inside) / len(inside)
            ece += len(inside) / len(pairs) * abs(mean - rate)
        else:
            mean = rate = 0.0
        rows.append(
            ReliabilityBin(
                lower=lower,
                upper=upper,
                count=len(inside),
                mean_confidence=mean,
                positive_rate=rate,
            )
        )
    brier = sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else 0.0
    base = sum(y for _, y in pairs) / len(pairs) if pairs else 0.0
    middle = [row for row in rows if 0.1 <= row.lower < 0.9]
    count = sum(row.count for row in middle)
    gaps = sum(row.count * abs(row.mean_confidence - row.positive_rate) for row in middle)
    return Calibration(
        count=len(pairs),
        ece=ece,
        brier=brier,
        bins=tuple(rows),
        zero_scorer_ece=base,
        middle_count=count,
        middle_ece=gaps / count if count else None,
        brier_skill=1 - brier / (base * (1 - base)) if 0 < base < 1 else None,
    )


def _pass_bar(
    keys: Score,
    links: Score,
    baselines: dict[str, Score],
    calibration: Calibration,
    databases: Sequence[DatabaseResult],
) -> tuple[Check, ...]:
    def check(name: str, threshold: float, actual: float, at_most: bool = False) -> Check:
        passed = actual <= threshold if at_most else actual >= threshold
        return Check(name=name, threshold=threshold, actual=actual, passed=passed, at_most=at_most)

    worst = min((d.relationships.f1 for d in databases), default=0.0)
    return (
        check("Relationship recall", RELATIONSHIP_RECALL_BAR, links.recall),
        check("Relationship precision", PRECISION_BAR, links.precision),
        check("Key recall", KEY_RECALL_BAR, keys.recall),
        check("ECE", 0.10, calibration.ece, at_most=True),
        *(
            Check(
                name=f"Relationship F1 beats {name} baseline",
                threshold=score.f1,
                actual=links.f1,
                passed=links.f1 > score.f1,
            )
            for name, score in baselines.items()
        ),
        check("Lowest per-database Relationship F1", 0.60, worst),
    )


def _decisions(keys: Score, links: Score) -> tuple[RateDecision, ...]:
    """The bar's rates. Claims of one database are not independent, so these are the narrowest
    intervals the counts allow; the per-database scores show the spread."""
    true_links = links.true_positives + links.false_negatives
    selected_links = links.true_positives + links.false_positives
    true_keys = keys.true_positives + keys.false_negatives
    return (
        decide("Relationship recall", links.recall, true_links, RELATIONSHIP_RECALL_BAR),
        decide("Relationship precision", links.precision, selected_links, PRECISION_BAR),
        decide("Key recall", keys.recall, true_keys, KEY_RECALL_BAR),
    )


def _shown_recall(
    kind: Literal["Key", "Relationship"], selected: Score, shown: Sequence[Score]
) -> ShownRecall:
    actual = selected.true_positives + selected.false_negatives
    recall = sum(s.true_positives for s in shown) / actual if actual else 0.0
    return ShownRecall(
        kind=kind,
        actual=actual,
        selected=selected.recall,
        selected_interval=wilson(selected.recall, actual),
        shown=recall,
        shown_interval=wilson(recall, actual),
    )


def _model_sha256(model: ScoringModel) -> str:
    return hashlib.sha256(model.model_dump_json().encode()).hexdigest()


def _score_and_select(
    collected: training.Collected, model: ScoringModel, config: RunConfig, phases: Phases
) -> tuple[Scored, Selection]:
    scored = score_inference(collected.inference, collected.structure, model, phases)
    selection = select(
        scored.keys,
        scored.relationships,
        collected.structure,
        min_key_confidence=config.min_key_confidence,
        min_relationship_confidence=config.min_relationship_confidence,
    )
    return scored, selection


def _declared_link(r: DeclaredRelationship) -> RelationshipId:
    return relationship_id(r.from_asset, r.from_columns, r.to_asset, r.to_columns)


def _selected_links(selection: Selection) -> list[RelationshipId]:
    return [_claimed_link(r) for r in selection.relationships]


def _claimed_link(r: InferredRelationship) -> RelationshipId:
    return relationship_id(
        r.dependent_asset, r.dependent_columns, r.referenced_asset, r.referenced_columns
    )


def _pairs(scored: Scored, benchmark: Benchmark) -> list[tuple[float, bool]]:
    """(confidence, is true) for every scored Relationship candidate, neutral ones left out."""
    true_links = {_declared_link(r) for r in benchmark.ground_truth.relationships}
    neutral = {
        _declared_link(n.relationship) for n in benchmark.undeclared_but_valid.relationships
    } - true_links
    return [
        (s.score.confidence, _link_id(s) in true_links)
        for s in scored.relationships
        if _link_id(s) not in neutral
    ]


def _similarity(scored: Scored) -> dict[RelationshipId, float]:
    return {_link_id(s): s.score.features["name_similarity"] for s in scored.relationships}


def _key_misses(false_positives: set[KeyId], false_negatives: set[KeyId]) -> list[Miss]:
    return [
        Miss(
            claim="key",
            error="false positive",
            subject=_describe_key(k),
            failure_class="unclassified",
        )
        for k in sorted(false_positives, key=_describe_key)
    ] + [
        Miss(
            claim="key",
            error="false negative",
            subject=_describe_key(k),
            failure_class="composite missed" if len(k[1]) > 1 else "unclassified",
        )
        for k in sorted(false_negatives, key=_describe_key)
    ]


def _link_misses(
    false_positives: set[RelationshipId],
    false_negatives: set[RelationshipId],
    benchmark: Benchmark,
    similarity: dict[RelationshipId, float],
    injected: Collection[RelationshipId] = (),
) -> list[Miss]:
    errors: tuple[tuple[Literal["false positive", "false negative"], set[RelationshipId]], ...]
    errors = (("false positive", false_positives), ("false negative", false_negatives))
    return [
        Miss(
            claim="relationship",
            error=error,
            subject=_describe_link(link),
            failure_class=_classify_link(link, error, benchmark, similarity, injected),
        )
        for error, links in errors
        for link in sorted(links, key=_describe_link)
    ]


def dead_column_score(
    findings: Sequence[Finding], clean: Sequence[AssetProfile], manifest: DirtyManifest
) -> Score:
    """Dead-column Findings on the variant against the injected column. A column already dead
    on the clean copy (`clean`: its profiles) is neutral: the benchmarks have dead columns that
    nobody labelled."""
    dead = {(f.asset, f.columns) for f in findings if f.finding == "dead_column"}
    natural = {(f.asset, f.columns) for f in dead_columns(clean)}
    killed = {(manifest.dead.asset, (manifest.dead.column,))} if manifest.dead else set()
    return Score(
        true_positives=len(dead & killed),
        false_positives=len(dead - killed - natural),
        false_negatives=len(killed - dead),
        neutral=len((dead - killed) & natural),
    )


def _findings(collected: training.Collected, selection: Selection) -> list[Finding]:
    """Findings as `analyze` derives them, including those that read the data again."""
    profiles = collected.inference.asset_profiles
    assert collected.prepared is not None
    with DuckDbDataProbe().open(collected.prepared.source, collected.prepared.password) as probe:
        checks = gather_checks(probe, selection, collected.structure, profiles)
    return derive_findings(
        selection,
        collected.structure,
        collected.declared_key_checks,
        collected.declared_containments,
        profiles,
        checks,
    )


FINDING_KINDS = (
    "suspicious_declared_link",
    "duplicated_attribute",
    "history_gap_or_overlap",
    "denormalized_columns",
)
_Identity = tuple[str, tuple[str, ...], str | None, tuple[str, ...]]


def _identity(f: Finding) -> _Identity:
    """What a Finding is about, as the injected fault names it. A denormalization is named by
    its determinant: the columns it fixes depend on what else the table holds."""
    columns = f.columns[:1] if f.finding == "denormalized_columns" else f.columns
    return f.asset, columns, f.referenced_asset, f.referenced_columns


def _injected(manifest: DirtyManifest) -> dict[str, _Identity | None]:
    s, d, h, n = manifest.suspicious, manifest.duplicated, manifest.history, manifest.denormalized
    return {
        "suspicious_declared_link": (
            (
                s.relationship.from_asset,
                s.relationship.from_columns,
                s.relationship.to_asset,
                s.relationship.to_columns,
            )
            if s
            else None
        ),
        "duplicated_attribute": (
            (
                d.relationship.from_asset,
                (d.child_column,),
                d.relationship.to_asset,
                (d.parent_column,),
            )
            if d
            else None
        ),
        "history_gap_or_overlap": (h.asset, (h.entity, h.start, h.end), None, ()) if h else None,
        "denormalized_columns": (n.asset, (n.determinant,), None, ()) if n else None,
    }


def finding_kind_scores(
    findings: Sequence[Finding], clean_findings: Sequence[Finding], manifest: DirtyManifest
) -> dict[str, Score]:
    """Per issue #39 kind, its Findings on the variant against the injected fault. A Finding
    that the clean copy has too, and that is not the injected one, is neutral: the benchmarks
    have duplicated attributes, histories and dependencies that nobody labelled."""
    scores = {}
    for kind, fault in _injected(manifest).items():
        found = {_identity(f) for f in findings if f.finding == kind}
        natural = {_identity(f) for f in clean_findings if f.finding == kind}
        injected = {fault} if fault else set()
        scores[kind] = Score(
            true_positives=len(found & injected),
            false_positives=len(found - injected - natural),
            false_negatives=len(injected - found),
            neutral=len((found - injected) & natural),
        )
    return scores


def _dirty_result(
    benchmark: Benchmark,
    variant: DirtyDatabase,
    collected: training.Collected,
    clean: training.Collected,
    model: ScoringModel,
    config: RunConfig,
    phases: Phases,
) -> DirtyResult:
    scored, selection = _score_and_select(collected, model, config, phases)
    findings = _findings(collected, selection)
    clean_findings = _findings(clean, _score_and_select(clean, model, config, phases)[1])
    links, false_positives, false_negatives = score_relationships(
        _selected_links(selection), benchmark.ground_truth, benchmark.undeclared_but_valid
    )
    manifest = variant.manifest
    orphaned = {_declared_link(i.relationship) for i in manifest.orphaned}
    violated = _declared_link(manifest.violated.relationship) if manifest.violated else None
    about = {
        (
            f.finding,
            relationship_id(f.asset, f.columns, f.referenced_asset or "", f.referenced_columns),
        )
        for f in findings
        if f.referenced_asset
    }
    reported = {link for kind, link in about if kind == "orphaned_values"}
    return DirtyResult(
        database=benchmark.name,
        dirty_sha256=variant.prepared.sha256,
        manifest=manifest,
        relationships=links,
        orphan_findings=Score(
            true_positives=len(reported & orphaned),
            false_positives=len(reported - orphaned),
            false_negatives=len(orphaned - reported),
        ),
        dead_column_findings=dead_column_score(findings, clean.inference.asset_profiles, manifest),
        finding_kinds=finding_kind_scores(findings, clean_findings, manifest),
        violated_declaration_found=("declared_relationship_violated", violated) in about,
        misses=tuple(
            _link_misses(
                false_positives,
                false_negatives,
                benchmark,
                _similarity(scored),
                orphaned | ({violated} if violated else set()),
            )
        ),
    )


def _ablation(
    benchmarks: Sequence[Benchmark],
    collected: Sequence[training.Collected],
    config: RunConfig,
    full_f1: float,
    full_ece: float,
) -> tuple[AblationRow, ...]:
    phases = Phases(logging.LoggerAdapter(_quiet, {}, merge_extra=True))
    rows = []
    kinds: tuple[tuple[Literal["key", "relationship"], tuple[str, ...]], ...]
    kinds = (("relationship", RELATIONSHIP_FEATURES), ("key", KEY_FEATURES))
    for kind, features in kinds:
        for feature in features:
            pooled: Score | None = None
            pairs: list[tuple[float, bool]] = []
            for benchmark, held_out in zip(benchmarks, collected, strict=True):
                others = [c for c in collected if c is not held_out]
                model = training.fit(others, f"ablation-without-{feature}", drop=feature)
                scored, selection = _score_and_select(held_out, model, config, phases)
                score = score_relationships(
                    _selected_links(selection),
                    benchmark.ground_truth,
                    benchmark.undeclared_but_valid,
                )[0]
                pooled = score if pooled is None else pooled + score
                pairs += _pairs(scored, benchmark)
            assert pooled is not None
            ece = _calibration(pairs).ece
            rows.append(
                AblationRow(
                    feature=feature,
                    model=kind,
                    relationship_f1=pooled.f1,
                    ece=ece,
                    delta_relationship_f1=pooled.f1 - full_f1,
                    delta_ece=ece - full_ece,
                )
            )
    return tuple(rows)


def evaluate_prepared(
    prepared: Sequence[tuple[Benchmark, Path | PreparedDatabase]],
    *,
    trace_id: str,
    code_commit: str | None = None,
    dirty: Mapping[str, DirtyDatabase] | None = None,
    ablation: bool = True,
) -> EvaluationReport:
    """Leave-one-database-out over already stripped benchmarks (a Path is a SQLite file), with
    the dirty variants given, by benchmark name, and the feature ablation unless turned off."""
    if len(prepared) < 2:
        raise EvaluationError(_TOO_FEW)
    dirty = dirty or {}
    started_at = datetime.now(UTC)
    shipped, shipped_sha = load_model()
    config = RunConfig(model=shipped, model_sha256=shipped_sha)
    log = logging.LoggerAdapter(logger, {}, merge_extra=True)
    phases = Phases(log)
    benchmarks = [b for b, _ in prepared]

    databases = [
        d if isinstance(d, PreparedDatabase) else PreparedDatabase.sqlite(b.name, d)
        for b, d in prepared
    ]
    collected, inference_ms = [], []
    for benchmark, database in zip(benchmarks, databases, strict=True):
        started = time.perf_counter()
        collected.append(training.collect(benchmark, database, config))
        inference_ms.append((time.perf_counter() - started) * 1000)
    collected_dirty = {
        b.name: training.collect(b, dirty[b.name].prepared, config)
        for b in benchmarks
        if b.name in dirty
    }

    results, dirty_results, pairs, folds = [], [], [], {}
    shown_keys, shown_links = [], []
    for index, (benchmark, held_out) in enumerate(zip(benchmarks, collected, strict=True)):
        version = f"{algorithm_version()}-without-{benchmark.name}"
        model = training.fit([c for c in collected if c is not held_out], version)
        folds[benchmark.name] = model
        started = time.perf_counter()
        scored, selection = _score_and_select(held_out, model, config, phases)
        latency = inference_ms[index] + (time.perf_counter() - started) * 1000

        truth, neutral = benchmark.ground_truth, benchmark.undeclared_but_valid
        key_score, key_fp, key_fn = score_keys(
            [key_id(k.asset, k.columns) for k in selection.keys], truth.keys
        )
        link_score, link_fp, link_fn = score_relationships(
            _selected_links(selection), truth, neutral
        )
        undecided, _ = undecided_claims(
            scored.keys,
            scored.relationships,
            selection,
            held_out.structure,
            config.model_copy(update={"model": model}),
        )
        extra_keys = [c for c in undecided if isinstance(c, InferredKey)]
        extra_links = [c for c in undecided if isinstance(c, InferredRelationship)]
        shown_keys.append(
            score_keys(
                [key_id(k.asset, k.columns) for k in (*selection.keys, *extra_keys)], truth.keys
            )[0]
        )
        shown_links.append(
            score_relationships(
                [*_selected_links(selection), *map(_claimed_link, extra_links)], truth, neutral
            )[0]
        )
        pairs += _pairs(scored, benchmark)
        misses = _key_misses(key_fp, key_fn)
        misses += _link_misses(link_fp, link_fn, benchmark, _similarity(scored))
        baselines = {
            "naming convention": score_relationships(naming_baseline(held_out), truth, neutral)[0],
            "containment only": score_relationships(containment_baseline(held_out), truth, neutral)[
                0
            ],
        }
        roles, role_misses = _role_scores(benchmarks, collected, index, selection, model, config)
        result = DatabaseResult(
            database=benchmark.name,
            engine=databases[index].engine,
            stripped_sha256=held_out.sha256,
            ground_truth_sha256=hashlib.sha256(truth.model_dump_json().encode()).hexdigest(),
            latency_ms=round(latency),
            keys=key_score,
            relationships=link_score,
            baselines=baselines,
            misses=tuple(misses),
            fold_model_version=version,
            roles=roles,
            role_misses=tuple(role_misses),
            shown_keys=shown_keys[-1],
            shown_relationships=shown_links[-1],
            undecided=len(undecided),
        )
        results.append(result)
        extra: dict[str, object] = {}
        if benchmark.name in dirty:
            dirty_result = _dirty_result(
                benchmark,
                dirty[benchmark.name],
                collected_dirty[benchmark.name],
                held_out,
                model,
                config,
                phases,
            )
            dirty_results.append(dirty_result)
            extra = {
                "dirty_relationship_recall": dirty_result.relationships.recall,
                "orphan_findings_recall": dirty_result.orphan_findings.recall,
                "orphan_findings_precision": dirty_result.orphan_findings.precision,
                "dead_column_findings_recall": dirty_result.dead_column_findings.recall,
                "dead_column_findings_precision": dirty_result.dead_column_findings.precision,
                "violated_declaration_found": dirty_result.violated_declaration_found,
            } | {
                f"{kind}_{measure}": getattr(score, measure)
                for kind, score in dirty_result.finding_kinds.items()
                for measure in ("recall", "precision")
            }
        log.info(
            "Fold %s: Relationship F1 %.2f, Key recall %.2f",
            benchmark.name,
            link_score.f1,
            key_score.recall,
            extra={
                "event": events.EVAL_FOLD_COMPLETED,
                "database": benchmark.name,
                "relationship_f1": link_score.f1,
                "key_recall": key_score.recall,
                "latency_ms": result.latency_ms,
                **extra,
            },
        )

    pooled_keys = sum((r.keys for r in results[1:]), results[0].keys)
    pooled_links = sum((r.relationships for r in results[1:]), results[0].relationships)
    pooled_baselines = {
        name: sum((r.baselines[name] for r in results[1:]), results[0].baselines[name])
        for name in BASELINES
    }
    pooled_roles: dict[str, dict[str, Score]] = {
        method: {
            role: sum((r.roles[method][role] for r in results[1:]), results[0].roles[method][role])
            for role in ROLES
        }
        for method in ROLE_METHODS
    }
    calibration = _calibration(pairs)
    checks = _pass_bar(pooled_keys, pooled_links, pooled_baselines, calibration, results)
    report = EvaluationReport(
        id=uuid4(),
        trace_id=trace_id,
        started_at=started_at,
        algorithm_version=algorithm_version(),
        code_commit=code_commit,
        config=config,
        databases=tuple(results),
        pooled_keys=pooled_keys,
        pooled_relationships=pooled_links,
        pooled_baselines=pooled_baselines,
        calibration=calibration,
        pass_bar=checks,
        decisions=_decisions(pooled_keys, pooled_links),
        passed=all(c.passed for c in checks),
        fold_models=folds,
        model=training.fit(collected, algorithm_version()),
        dirty=tuple(dirty_results),
        pooled_dirty_relationships=_pooled([d.relationships for d in dirty_results]),
        pooled_orphan_findings=_pooled([d.orphan_findings for d in dirty_results]),
        pooled_dead_column_findings=_pooled([d.dead_column_findings for d in dirty_results]),
        pooled_finding_kinds={
            kind: pooled
            for kind in FINDING_KINDS
            if (pooled := _pooled([d.finding_kinds[kind] for d in dirty_results]))
        },
        ablation=(
            _ablation(benchmarks, collected, config, pooled_links.f1, calibration.ece)
            if ablation
            else ()
        ),
        pooled_roles=pooled_roles,
        shown_recall=(
            _shown_recall("Relationship", pooled_links, shown_links),
            _shown_recall("Key", pooled_keys, shown_keys),
        ),
    )
    log.info(
        "Evaluation %s: pass bar %s",
        report.id,
        "met" if report.passed else "missed",
        extra={
            "event": events.EVAL_COMPLETED,
            "report_id": str(report.id),
            "passed": report.passed,
        },
    )
    return report


def evaluate_holdout(
    benchmark: Benchmark,
    model: ScoringModel,
    model_sha256: str,
    *,
    trace_id: str,
    code_commit: str | None = None,
) -> HoldoutReport:
    """Score the sealed holdout with `model`, on its stripped SQLite copy."""
    if benchmark.name in {t.database for t in model.trained_on}:
        raise EvaluationError(f"The model was trained on {benchmark.name}: not a holdout.")
    started_at = datetime.now(UTC)
    config = RunConfig(model=model, model_sha256=model_sha256)
    phases = Phases(logging.LoggerAdapter(logger, {}, merge_extra=True))
    started = time.perf_counter()
    database = PreparedDatabase.sqlite(benchmark.name, prepare(benchmark))
    collected = training.collect(benchmark, database, config)
    scored, selection = _score_and_select(collected, model, config, phases)
    latency = round((time.perf_counter() - started) * 1000)
    truth, neutral = benchmark.ground_truth, benchmark.undeclared_but_valid
    keys, key_fp, key_fn = score_keys(
        [key_id(k.asset, k.columns) for k in selection.keys], truth.keys
    )
    links, link_fp, link_fn = score_relationships(_selected_links(selection), truth, neutral)
    # The benchmarks' classes, from the structure and the claims only (ticket 015).
    misses = _key_misses(key_fp, key_fn)
    misses += _link_misses(link_fp, link_fn, benchmark, _similarity(scored))
    result = DatabaseResult(
        database=benchmark.name,
        engine=database.engine,
        stripped_sha256=database.sha256,
        ground_truth_sha256=hashlib.sha256(truth.model_dump_json().encode()).hexdigest(),
        latency_ms=latency,
        keys=keys,
        relationships=links,
        baselines={
            "naming convention": score_relationships(naming_baseline(collected), truth, neutral)[0],
            "containment only": score_relationships(
                containment_baseline(collected), truth, neutral
            )[0],
        },
        misses=tuple(misses),
        fold_model_version=model.version,
    )
    return HoldoutReport(
        id=uuid4(),
        trace_id=trace_id,
        started_at=started_at,
        algorithm_version=algorithm_version(),
        code_commit=code_commit,
        model_version=model.version,
        model_sha256=model_sha256,
        trained_on=tuple(t.database for t in model.trained_on),
        result=result,
        calibration=_calibration(_pairs(scored, benchmark)),
    )


def _pooled(scores: Sequence[Score]) -> Score | None:
    return sum(scores[1:], scores[0]) if scores else None


def _link_id_of(containment: Containment) -> RelationshipId:
    return relationship_id(*_parts(containment.candidate))


Engine = Literal["sqlite", "postgresql"]


def evaluate(
    names: Sequence[str],
    *,
    trace_id: str,
    code_commit: str | None = None,
    cache: Path | None = None,
    engine: Engine = "sqlite",
    server_url: str | None = None,
) -> EvaluationReport:
    """Prepare each named benchmark (downloading pinned files on first use) and evaluate.

    With `engine="postgresql"`, each benchmark gets its own database on the server whose
    maintenance database URL is `server_url`."""
    if len(names) < 2:
        raise EvaluationError(_TOO_FEW)
    benchmarks = [load_benchmark(name) for name in names]
    if engine == "postgresql":
        if not server_url:
            raise EvaluationError("PostgreSQL benchmarks need a server URL.")
        clean = [(b, prepare_postgres(b, server_url, cache)) for b in benchmarks]
        variants = {b.name: prepare_dirty(b, database, server_url) for b, database in clean}
        prepared: list[tuple[Benchmark, Path | PreparedDatabase]] = list(clean)
        return evaluate_prepared(
            prepared, trace_id=trace_id, code_commit=code_commit, dirty=variants
        )
    prepared = [(b, prepare(b, cache)) for b in benchmarks]
    return evaluate_prepared(prepared, trace_id=trace_id, code_commit=code_commit)


class Parity(_Frozen):
    """The Keys and Relationships one benchmark gets on each engine, schema names dropped."""

    database: str
    claims: dict[str, tuple[str, ...]]

    @property
    def identical(self) -> bool:
        return len(set(self.claims.values())) == 1


def _unqualified(asset: str) -> str:
    return asset.partition(".")[2]


def engine_parity(name: str, *, server_url: str, cache: Path | None = None) -> Parity:
    """Analyze a benchmark on PostgreSQL and on its SQLite copy with the shipped model (ticket
    008: the same database must give identical Keys and Relationships on both engines)."""
    benchmark = load_benchmark(name)
    return _parity(
        benchmark,
        {
            "postgresql": prepare_postgres(benchmark, server_url, cache),
            "sqlite": prepare_sqlite_copy(benchmark, server_url, cache),
        },
    )


def file_parity(benchmark: Benchmark, stripped: Path) -> Parity:
    """Analyze a stripped SQLite benchmark, its DuckDB copy and its Parquet folder copy with the
    shipped model: identical Keys and Relationships on each."""
    return _parity(benchmark, local_copies(benchmark.name, stripped))


def _parity(benchmark: Benchmark, databases: Mapping[str, PreparedDatabase]) -> Parity:
    shipped, sha256 = load_model()
    config = RunConfig(model=shipped, model_sha256=sha256)
    log = logging.LoggerAdapter(logger, {}, merge_extra=True)
    claims: dict[str, tuple[str, ...]] = {}
    for engine, database in databases.items():
        collected = training.collect(benchmark, database, config)
        _, selection = _score_and_select(collected, shipped, config, Phases(log))
        claims[engine] = tuple(
            sorted(
                [f"key {_unqualified(k.asset)} ({', '.join(k.columns)})" for k in selection.keys]
                + [
                    f"relationship {_unqualified(r.dependent_asset)} "
                    f"({', '.join(r.dependent_columns)}) -> {_unqualified(r.referenced_asset)} "
                    f"({', '.join(r.referenced_columns)})"
                    for r in selection.relationships
                ]
            )
        )
    return Parity(database=benchmark.name, claims=claims)


def write_evaluation(report: EvaluationReport, directory: Path) -> Path:
    """In a new directory: `evaluation.json`, `evaluation.html`, the model fit on every database
    (`sa-model-<version>.json`) and each fold model. Returns the JSON path."""
    directory.mkdir(parents=True, exist_ok=False)
    models = {f"sa-model-{report.algorithm_version}.json": report.model} | {
        f"sa-model-{report.algorithm_version}-without-{database}.json": model
        for database, model in report.fold_models.items()
    }
    for name, model in models.items():
        (directory / name).write_text(
            model.model_dump_json(indent=2) + "\n", encoding="utf-8", newline=""
        )
    path = directory / "evaluation.json"
    document = report.model_dump_json(indent=2)
    path.write_text(document + "\n", encoding="utf-8", newline="")
    write_evaluation_page(document, directory, f"Evaluation {report.id}")
    return path
