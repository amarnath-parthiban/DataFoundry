"""Claims: the inferred Keys, Relationships and roles, and the Findings, an AnalysisRun produces.

Each kind is its own class (ticket 010); all share an ID, a confidence, whether they match a
declared constraint, Evidence, and a canonical `subject_key` that later runs of the same
DataSource use to show earlier Verdicts.
"""

from collections.abc import Sequence
from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

CLAIM_SCHEMA_VERSION: Literal[1] = 1

# "undecided" is a candidate the run nearly selected, kept for a person to review.
Tier = Literal["selected", "undecided"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Rival(_Frozen):
    """A candidate the claim beat, with its confidence and the feature it lost most on."""

    subject: str
    confidence: float
    lost_on: str | None
    # The model's confidence, when a reject Verdict lowered `confidence` (ticket 017).
    original_confidence: float | None = None


class Evidence(_Frozen):
    schema_version: Literal[1] = CLAIM_SCHEMA_VERSION
    features: dict[str, float] = Field(default_factory=dict)
    contributions: dict[str, float] = Field(default_factory=dict)
    rivals: tuple[Rival, ...] = ()
    # Observed counts behind the claim, such as distinct and missing values for an orphan.
    observations: dict[str, float] = Field(default_factory=dict)


def _columns(columns: tuple[str, ...]) -> str:
    return ", ".join(columns)


def key_subject_key(asset: str, columns: Sequence[str]) -> str:
    return f"key:{asset}({_columns(tuple(sorted(columns)))})"


def relationship_subject_key(
    dependent_asset: str,
    dependent_columns: Sequence[str],
    referenced_asset: str,
    referenced_columns: Sequence[str],
) -> str:
    pairs = sorted(zip(dependent_columns, referenced_columns, strict=True))
    dependent = _columns(tuple(d for d, _ in pairs))
    referenced = _columns(tuple(r for _, r in pairs))
    return f"relationship:{dependent_asset}({dependent})->{referenced_asset}({referenced})"


class InferredKey(_Frozen):
    kind: Literal["key"] = "key"
    id: UUID
    asset: str
    columns: tuple[str, ...]
    confidence: float
    matches_declared: bool
    evidence: Evidence
    tier: Tier = "selected"  # a claim stored before undecided ones were kept has no tier
    reason: str | None = None  # why it was not selected, on an undecided claim

    @property
    def subject_key(self) -> str:
        return key_subject_key(self.asset, self.columns)

    def describe(self) -> str:
        return f"{self.asset} ({_columns(self.columns)})"


class InferredRelationship(_Frozen):
    kind: Literal["relationship"] = "relationship"
    id: UUID
    dependent_asset: str
    dependent_columns: tuple[str, ...]
    referenced_asset: str
    referenced_columns: tuple[str, ...]
    confidence: float
    matches_declared: bool
    evidence: Evidence
    tier: Tier = "selected"
    reason: str | None = None

    @property
    def subject_key(self) -> str:
        return relationship_subject_key(
            self.dependent_asset,
            self.dependent_columns,
            self.referenced_asset,
            self.referenced_columns,
        )

    def describe(self) -> str:
        return (
            f"{self.dependent_asset} ({_columns(self.dependent_columns)})"
            f" -> {self.referenced_asset} ({_columns(self.referenced_columns)})"
        )


FindingKind = Literal[
    "orphaned_values",
    "declared_key_violated",
    "declared_relationship_violated",
    "asset_without_key",
    "dead_column",
    "suspicious_declared_link",
    "duplicated_attribute",
    "history_gap_or_overlap",
    "denormalized_columns",
]


class Finding(_Frozen):
    kind: Literal["finding"] = "finding"
    tier: ClassVar[Tier] = "selected"
    id: UUID
    finding: FindingKind
    asset: str
    # The columns concerned, and for a Relationship the columns it references.
    columns: tuple[str, ...] = ()
    referenced_asset: str | None = None
    referenced_columns: tuple[str, ...] = ()
    confidence: float
    matches_declared: bool | None = None
    evidence: Evidence
    message: str

    @property
    def subject_key(self) -> str:
        target = (
            f"->{self.referenced_asset}({_columns(self.referenced_columns)})"
            if self.referenced_asset
            else ""
        )
        return f"finding:{self.finding}:{self.asset}({_columns(self.columns)}){target}"


AssetRole = Literal["lookup", "junction", "fact", "history", "entity"]
ROLES: tuple[AssetRole, ...] = ("lookup", "junction", "fact", "history", "entity")


class InferredRole(_Frozen):
    """A data asset's role (ticket 016). No source declares one, so it never matches."""

    kind: Literal["role"] = "role"
    tier: ClassVar[Tier] = "selected"
    id: UUID
    asset: str
    role: AssetRole
    confidence: float
    matches_declared: None = None
    evidence: Evidence
    message: str

    @property
    def subject_key(self) -> str:
        return f"role:{self.role}:{self.asset}"

    def describe(self) -> str:
        return f"{self.asset}: {self.role}"


Claim = Annotated[
    InferredKey | InferredRelationship | Finding | InferredRole, Field(discriminator="kind")
]


class ClaimChange(_Frozen):
    old: Claim
    new: Claim


class ClaimDiff(_Frozen):
    """Two runs' claims matched by `subject_key`, each list sorted by it."""

    added: tuple[Claim, ...] = ()
    removed: tuple[Claim, ...] = ()
    # Matched claims whose confidence moved by more than the threshold.
    changed: tuple[ClaimChange, ...] = ()
    unchanged: int = 0


def diff_claims(old: Sequence[Claim], new: Sequence[Claim], threshold: float) -> ClaimDiff:
    before = {c.subject_key: c for c in old}
    after = {c.subject_key: c for c in new}
    matched = sorted(before.keys() & after.keys())
    changed = tuple(
        ClaimChange(old=before[s], new=after[s])
        for s in matched
        if abs(after[s].confidence - before[s].confidence) > threshold
    )
    return ClaimDiff(
        added=tuple(after[s] for s in sorted(after.keys() - before.keys())),
        removed=tuple(before[s] for s in sorted(before.keys() - after.keys())),
        changed=changed,
        unchanged=len(matched) - len(changed),
    )
