"""Joint selection of Keys and Relationships, HoPF-style (ticket 007), then reconciliation.

Keys and Relationships are chosen together: a Relationship is kept only if it references a
selected Key, and each dependent column set references at most one Key. Losers are not kept as
claims; each is recorded as a rival in the winner's Evidence. Inference ran blind to declared
constraints; reconciliation marks which claims match one.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID, uuid4

from schema_archaeologist.domain.claims import Evidence, InferredKey, InferredRelationship, Rival
from schema_archaeologist.domain.scoring import Score, ScoredKey, ScoredRelationship
from schema_archaeologist.domain.structure import SnapshotStructure


def lost_on(winner: Score, rival: Score) -> str | None:
    """The feature whose contribution most favours the winner."""
    gaps = {
        name: winner.contributions[name] - rival.contributions.get(name, 0.0)
        for name in winner.contributions
    }
    best = max(gaps, key=lambda name: gaps[name], default=None)
    return best if best is not None and gaps[best] > 0 else None


def _evidence(score: Score, rivals: Iterable[Rival], observations: dict[str, float]) -> Evidence:
    return Evidence(
        features=score.features,
        contributions=score.contributions,
        rivals=tuple(sorted(rivals, key=lambda r: -r.confidence)[:5]),
        observations=observations,
    )


def key_subject(scored: ScoredKey) -> str:
    return f"{scored.key.asset} ({', '.join(scored.key.columns)})"


def relationship_subject(scored: ScoredRelationship) -> str:
    c = scored.containment.candidate
    return (
        f"{c.dependent_asset} ({', '.join(c.dependent_columns)})"
        f" -> {c.referenced_asset} ({', '.join(c.referenced_columns)})"
    )


def key_claim(
    scored: ScoredKey, rivals: Iterable[Rival], *, claim_id: UUID, matches_declared: bool
) -> InferredKey:
    return InferredKey(
        id=claim_id,
        asset=scored.key.asset,
        columns=scored.key.columns,
        confidence=scored.score.confidence,
        matches_declared=matches_declared,
        evidence=_evidence(scored.score, rivals, {}),
    )


def relationship_claim(
    scored: ScoredRelationship, rivals: Iterable[Rival], *, claim_id: UUID, matches_declared: bool
) -> InferredRelationship:
    containment = scored.containment
    c = containment.candidate
    return InferredRelationship(
        id=claim_id,
        dependent_asset=c.dependent_asset,
        dependent_columns=c.dependent_columns,
        referenced_asset=c.referenced_asset,
        referenced_columns=c.referenced_columns,
        confidence=scored.score.confidence,
        matches_declared=matches_declared,
        evidence=_evidence(
            scored.score,
            rivals,
            {
                "dependent_distinct": containment.dependent_distinct,
                "missing_distinct": containment.missing_distinct,
            },
        ),
    )


@dataclass(frozen=True)
class Selection:
    keys: list[InferredKey]
    relationships: list[InferredRelationship]


def select(
    keys: Sequence[ScoredKey],
    relationships: Sequence[ScoredRelationship],
    structure: SnapshotStructure,
    *,
    min_key_confidence: float,
    min_relationship_confidence: float,
    new_id: Callable[[], UUID] = uuid4,
) -> Selection:
    declared_keys = {(k.asset, frozenset(k.columns)) for k in structure.keys}
    declared_links = {
        (r.from_asset, r.to_asset, frozenset(zip(r.from_columns, r.to_columns, strict=True)))
        for r in structure.relationships
    }

    by_asset: dict[str, list[ScoredKey]] = defaultdict(list)
    for scored in keys:
        by_asset[scored.key.asset].append(scored)
    chosen_keys: list[InferredKey] = []
    selected: set[tuple[str, tuple[str, ...]]] = set()
    for asset, candidates in sorted(by_asset.items()):
        # Nested Keys exclude each other: of a Key and its superset, the more confident wins.
        winners: list[ScoredKey] = []
        losers = [k for k in candidates if k.score.confidence < min_key_confidence]
        for option in sorted(candidates, key=lambda k: -k.score.confidence):
            if option.score.confidence < min_key_confidence:
                continue
            mine = set(option.key.columns)
            if any(mine < set(w.key.columns) or mine > set(w.key.columns) for w in winners):
                losers.append(option)
            else:
                winners.append(option)
        for winner in winners:
            selected.add((asset, winner.key.columns))
            rivals = [
                Rival(
                    subject=key_subject(loser),
                    confidence=loser.score.confidence,
                    lost_on=lost_on(winner.score, loser.score),
                    original_confidence=loser.score.original_confidence,
                )
                for loser in losers
            ]
            chosen_keys.append(
                key_claim(
                    winner,
                    rivals,
                    claim_id=new_id(),
                    matches_declared=(asset, frozenset(winner.key.columns)) in declared_keys,
                )
            )

    by_dependent: dict[tuple[str, tuple[str, ...]], list[ScoredRelationship]] = defaultdict(list)
    for link in relationships:
        c = link.containment.candidate
        by_dependent[(c.dependent_asset, c.dependent_columns)].append(link)
    chosen_links: list[InferredRelationship] = []
    for (asset, columns), options in sorted(by_dependent.items()):
        eligible = [
            r
            for r in options
            if (
                r.containment.candidate.referenced_asset,
                r.containment.candidate.referenced_columns,
            )
            in selected
            and r.score.confidence >= min_relationship_confidence
        ]
        if not eligible:
            continue
        best = max(eligible, key=lambda r: r.score.confidence)
        c = best.containment.candidate
        rivals = [
            Rival(
                subject=relationship_subject(other),
                confidence=other.score.confidence,
                lost_on=lost_on(best.score, other.score),
                original_confidence=other.score.original_confidence,
            )
            for other in options
            if other is not best
        ]
        chosen_links.append(
            relationship_claim(
                best,
                rivals,
                claim_id=new_id(),
                matches_declared=(
                    asset,
                    c.referenced_asset,
                    frozenset(zip(columns, c.referenced_columns, strict=True)),
                )
                in declared_links,
            )
        )
    return Selection(keys=chosen_keys, relationships=chosen_links)
