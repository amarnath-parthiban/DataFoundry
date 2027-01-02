"""Undecided claims: the candidates a run nearly selected, kept for a person to review.

A candidate is undecided when it scored at least `MIN_UNDECIDED_CONFIDENCE`, too little to be
selected, and selection found nothing for its columns. Selection has already run and sees none
of this, so the selected claims are the same with or without it.
"""

from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from uuid import uuid4

from schema_archaeologist.domain.claims import InferredKey, InferredRelationship, Rival
from schema_archaeologist.domain.runs import RunConfig, UndecidedCounts
from schema_archaeologist.domain.scoring import (
    Coefficients,
    Score,
    ScoredKey,
    ScoredRelationship,
)
from schema_archaeologist.domain.selection import (
    Selection,
    key_claim,
    key_subject,
    lost_on,
    relationship_claim,
    relationship_subject,
)
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.domain.verdicts import identity

MIN_UNDECIDED_CONFIDENCE = 0.2

# What to say when a feature is what held a candidate back most. LACKING features speak for a
# candidate and are low here; PRESENT ones speak against it and are high. A feature with next
# to no weight, or that most true claims lack too, has no entry.
LACKING = {
    "containment": "some of its values have no match in the referenced columns",
    "name_similarity": "the column names differ",
    "names_referenced_table": "the column name does not clearly name the referenced table",
    "range_fit": "its range of values does not clearly fit the referenced one",
    "exact_type_match": "the column types differ",
    "most_specific": "a smaller table holds its values at least as well",
    "key_name": "its columns are not all named like a Key",
    "first_position": "it leaves out the table's first column",
    "leading": "its columns are not the table's first ones",
    "integer_type": "not all its columns are integers",
    "short_values": "some of its values are long",
    "references": "few other columns could reference it",
}
PRESENT = {
    "length_difference": "its values differ in length from the referenced ones",
    "table_size_ratio": "its table is larger than the referenced one",
    "dependent_uniqueness": "its values repeat less than a reference's usually do",
    "dependent_is_key": "its columns are a Key of their own table",
    "width": "it takes more than one column",
    "redundant": "fewer of its columns are already unique",
    "inside_association": "it is only part of what looks like an association table's Key",
}
_PHRASES = LACKING | PRESENT


def undecided_claims(
    keys: Sequence[ScoredKey],
    relationships: Sequence[ScoredRelationship],
    selection: Selection,
    structure: SnapshotStructure,
    config: RunConfig,
    rejected: Collection[tuple[object, ...]] = (),
) -> tuple[list[InferredKey | InferredRelationship], UndecidedCounts]:
    """The undecided claims of a run that made `selection`. `rejected` holds the subjects
    (`identity`) a person rejected: they are decided, so they and the Relationships that
    reference a rejected Key are left out."""
    declared = {*map(identity, structure.keys), *map(identity, structure.relationships)}
    selected_keys: dict[str, list[set[str]]] = defaultdict(list)
    for key in selection.keys:
        selected_keys[key.asset].append(set(key.columns))
    settled = {(r.dependent_asset, r.dependent_columns) for r in selection.relationships}
    kept: list[InferredKey | InferredRelationship] = []

    by_asset: dict[str, list[ScoredKey]] = defaultdict(list)
    for option in keys:
        by_asset[option.key.asset].append(option)
    for option in keys:
        mine = set(option.key.columns)
        if (
            not MIN_UNDECIDED_CONFIDENCE <= option.score.confidence < config.min_key_confidence
            or identity(option) in rejected
            # Nested Keys exclude each other, as in selection.
            or any(mine <= other or mine >= other for other in selected_keys[option.key.asset])
        ):
            continue
        claim = key_claim(
            option,
            _others(option, by_asset[option.key.asset], key_subject),
            claim_id=uuid4(),
            matches_declared=identity(option) in declared,
        )
        reason = _reason("Key", option.score, config.min_key_confidence, config.model.keys)
        kept.append(claim.model_copy(update={"tier": "undecided", "reason": reason}))

    by_dependent: dict[tuple[str, tuple[str, ...]], list[ScoredRelationship]] = defaultdict(list)
    for link in relationships:
        c = link.containment.candidate
        by_dependent[(c.dependent_asset, c.dependent_columns)].append(link)
    for link in relationships:
        c = link.containment.candidate
        dependent = (c.dependent_asset, c.dependent_columns)
        minimum = config.min_relationship_confidence
        if (
            not MIN_UNDECIDED_CONFIDENCE <= link.score.confidence < minimum
            or dependent in settled
            or identity(link) in rejected
            or ("key", c.referenced_asset, tuple(sorted(c.referenced_columns))) in rejected
        ):
            continue
        found = relationship_claim(
            link,
            _others(link, by_dependent[dependent], relationship_subject),
            claim_id=uuid4(),
            matches_declared=identity(link) in declared,
        )
        reason = _reason("Relationship", link.score, minimum, config.model.relationships)
        if set(c.referenced_columns) not in selected_keys[c.referenced_asset]:
            reason += " The columns it references are not a selected Key either."
        kept.append(found.model_copy(update={"tier": "undecided", "reason": reason}))

    return kept, UndecidedCounts(
        min_confidence=MIN_UNDECIDED_CONFIDENCE,
        kept=len(kept),
        below=sum(
            score.confidence < MIN_UNDECIDED_CONFIDENCE
            for score in (*(k.score for k in keys), *(r.score for r in relationships))
        ),
    )


def _others[T: (ScoredKey, ScoredRelationship)](
    mine: T, options: Sequence[T], subject: Callable[[T], str]
) -> list[Rival]:
    """The other candidates it stands beside. It beat only those that scored lower, so only
    they get the feature they lost most on."""
    return [
        Rival(
            subject=subject(other),
            confidence=other.score.confidence,
            lost_on=lost_on(mine.score, other.score)
            if other.score.confidence < mine.score.confidence
            else None,
            original_confidence=other.score.original_confidence,
        )
        for other in options
        if other is not mine
    ]


def _reason(kind: str, score: Score, needed: float, coefficients: Coefficients) -> str:
    text = f"It scored {score.confidence:.2f}, and a {kind} needs {needed:.2f} to be selected."
    feature = held_back_by(score.features, coefficients)
    return f"{text} What held it back most: {_PHRASES[feature]}." if feature else text


def held_back_by(features: Mapping[str, float], coefficients: Coefficients) -> str | None:
    """The feature that cost the candidate most, against the best value each could have had."""
    costs: dict[str, float] = {}
    for name, weight in coefficients.weights.items():
        value = features[name]
        if name == "names_referenced_table" and features.get("most_specific") == 0:
            continue  # it is 0 then whatever the name says (`relationship_features`)
        if name in LACKING:
            costs[name] = weight * (1 - value)
        elif name in PRESENT:
            # A Key has at least one column, so its first one costs nothing.
            costs[name] = -weight * (value - (name == "width"))
    worst = max(costs, key=lambda name: costs[name], default=None)
    return worst if worst is not None and costs[worst] > 0 else None
