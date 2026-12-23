"""SchemaGraph, version 1: one reviewed description of how a source's tables join, for use
outside Schema Archaeologist (ADR 0020).

It is computed from the snapshot, the run's claims and the Verdicts each time it is read, and
never stored. Adding an optional field keeps the version. Removing or renaming a field, or
changing what one means, raises it.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

from schema_archaeologist.domain.claims import (
    AssetRole,
    Claim,
    InferredKey,
    InferredRelationship,
    InferredRole,
)
from schema_archaeologist.domain.profiles import CheckCounts
from schema_archaeologist.domain.runs import AnalysisRun
from schema_archaeologist.domain.structure import SchemaSnapshot
from schema_archaeologist.domain.verdicts import Decision, identity

GRAPH_SCHEMA_VERSION: Literal[1] = 1

_DECISIONS: dict[Decision | None, Literal["accepted", "rejected", "none"]] = {
    "accept": "accepted",
    "reject": "rejected",
    None: "none",
}


class _Contract(BaseModel):
    # A reader ignores a field it does not know, unlike this module's own documents.
    model_config = ConfigDict(frozen=True, extra="ignore")


class GraphAsset(_Contract):
    name: str
    # The run's label, unless a Verdict rejects it; `claim_id` is that label's claim.
    role: AssetRole | None
    row_count: int | None
    claim_id: UUID | None


class _GraphItem(_Contract):
    origin: Literal["declared", "inferred", "both"]
    # The next three describe the run's claim. All are None for a declaration the run did not
    # claim itself, which has no Evidence to link to.
    tier: Literal["selected", "undecided"] | None
    confidence: float | None
    claim_id: UUID | None
    decision: Literal["accepted", "rejected", "none"]

    @model_validator(mode="after")
    def _claimed_unless_only_declared(self) -> Self:
        missing = [v is None for v in (self.tier, self.confidence, self.claim_id)]
        if missing != [self.origin == "declared"] * 3:
            raise ValueError(
                "tier, confidence and claim_id are all null when the origin is 'declared',"
                " and all set otherwise"
            )
        return self

    @property
    def use(self) -> Literal["accepted", "declared", "selected"] | None:
        """The rule for consumers: why this item may be used, or None when it may not. An
        undecided item needs an accept."""
        if self.decision == "accepted":
            return "accepted"
        if self.origin != "inferred":
            return "declared"
        if self.tier == "selected" and self.decision == "none":
            return "selected"
        return None


class GraphKey(_GraphItem):
    asset: str
    columns: tuple[str, ...]


class GraphRelationship(_GraphItem):
    child_asset: str
    child_columns: tuple[str, ...]
    parent_asset: str
    parent_columns: tuple[str, ...]


class GraphCoverage(_Contract):
    """The run's checks of candidate composite Keys and Relationships. Its checks for Findings
    are left out: they say nothing about joins."""

    checked: int
    capped: int
    failed: int


class SchemaGraph(_Contract):
    schema_version: Literal[1]
    source_id: UUID
    snapshot_id: UUID
    run_id: UUID
    code_version: str
    code_commit: str | None
    assets: tuple[GraphAsset, ...]
    keys: tuple[GraphKey, ...]
    relationships: tuple[GraphRelationship, ...]
    # None for a run stored before its checks were counted.
    coverage: GraphCoverage | None


def build_graph(
    snapshot: SchemaSnapshot,
    run: AnalysisRun,
    claims: Sequence[Claim],
    decisions: Mapping[tuple[object, ...], Decision],
) -> SchemaGraph:
    """The snapshot's declarations and the run's claims, one item per Key or Relationship, each
    with the decision on its subject (see `identity`)."""
    structure = snapshot.structure
    claimed = {identity(c): c for c in claims}
    declared = {*map(identity, structure.keys), *map(identity, structure.relationships)}
    # An undecided claim about a declared item keeps the declaration's place and column order.
    listed = [c for c in claims if c.tier == "selected" or identity(c) not in declared]

    def standing(subject: tuple[object, ...]) -> dict[str, Any]:
        decision = _DECISIONS[decisions.get(subject)]
        claim = claimed.get(subject)
        if claim is None:
            unclaimed = dict.fromkeys(("tier", "confidence", "claim_id"))
            return {"origin": "declared", "decision": decision, **unclaimed}
        return {
            "origin": "both" if subject in declared else "inferred",
            "decision": decision,
            "tier": claim.tier,
            "confidence": claim.confidence,
            "claim_id": claim.id,
        }

    # Later entries win: a declaration over a claim, and a primary key over a unique
    # constraint on the same columns.
    declared_keys = sorted(structure.keys, key=lambda k: k.kind == "primary")
    keys = {identity(c): (c.asset, c.columns) for c in listed if isinstance(c, InferredKey)} | {
        identity(k): (k.asset, k.columns) for k in declared_keys
    }
    links = {
        identity(c): (
            c.dependent_asset,
            c.dependent_columns,
            c.referenced_asset,
            c.referenced_columns,
        )
        for c in listed
        if isinstance(c, InferredRelationship)
    }
    for r in structure.relationships:
        # A claim can pair the same columns in another order. The order says nothing about the
        # join, but Data Mirage's rows depend on it: it has always used the lower one.
        ends = (r.from_asset, r.from_columns, r.to_asset, r.to_columns)
        links[identity(r)] = min(ends, links.get(identity(r), ends))
    roles = {
        c.asset: c
        for c in claims
        if isinstance(c, InferredRole) and decisions.get(identity(c)) != "reject"
    }
    return SchemaGraph(
        schema_version=GRAPH_SCHEMA_VERSION,
        source_id=snapshot.data_source_id,
        snapshot_id=snapshot.id,
        run_id=run.id,
        code_version=run.algorithm_version,
        code_commit=None,  # no run stores its commit yet
        assets=tuple(
            GraphAsset(
                name=a.qualified_name,
                role=label.role if (label := roles.get(a.qualified_name)) else None,
                row_count=run.metadata.row_counts.get(a.qualified_name),
                claim_id=label.id if label else None,
            )
            for a in structure.assets
        ),
        keys=tuple(
            GraphKey(asset=asset, columns=columns, **standing(subject))
            for subject, (asset, columns) in keys.items()
        ),
        relationships=tuple(
            GraphRelationship(
                child_asset=child,
                child_columns=child_columns,
                parent_asset=parent,
                parent_columns=parent_columns,
                **standing(subject),
            )
            for subject, (child, child_columns, parent, parent_columns) in links.items()
        ),
        coverage=_coverage(run.metadata.checks),
    )


def _coverage(checks: Mapping[str, CheckCounts] | None) -> GraphCoverage | None:
    if checks is None:
        return None
    counts = [checks[kind] for kind in ("composite_key", "relationship")]
    return GraphCoverage(
        checked=sum(c.checked for c in counts),
        capped=sum(c.capped for c in counts),
        failed=sum(sum(c.failed.values()) for c in counts),
    )
