"""The document a data engineer sends a colleague about a database nobody documented (ticket 517):
each table's purpose, Keys, joins, doubts and columns, from one run and the Verdicts that count.

It holds names and counts only, never a score or a value from the source, because the file is made
to be sent. Its words are for a reader who has never seen DataFoundry.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, assert_never
from uuid import UUID

from schema_archaeologist.domain.claims import (
    AssetRole,
    Claim,
    Finding,
    InferredKey,
    InferredRelationship,
)
from schema_archaeologist.domain.graph import GraphKey, GraphRelationship, SchemaGraph
from schema_archaeologist.domain.runs import AnalysisRun
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.domain.undecided import held_back_by
from schema_archaeologist.domain.verdicts import Decision

# Provisional: from this confidence on, an unconfirmed Key or join is called strong, not probable.
# It is the prototype's guess, until ticket 518 measures how often a strong one is wrong.
STRONG_CONFIDENCE = 0.8
MOST_USED = 8

Certainty = Literal["confirmed", "declared", "strong", "probable"]
# The most certain first: what it is called, and what that means.
CERTAINTY: dict[Certainty, tuple[str, str]] = {
    "confirmed": ("Confirmed by a person", "Somebody checked it and said that it is right."),
    "declared": ("Declared by the database", "The database itself states it."),
    "strong": (
        "Strong",
        "Worked out from the data, and the signs are good. Nobody has confirmed it.",
    ),
    "probable": (
        "Probable",
        "Worked out from the data, with some doubt. Check it before you rely on it.",
    ),
}
PURPOSE: dict[AssetRole | None, str] = {
    "lookup": "A short list of codes or names, for other tables to use.",
    "junction": "Pairs up rows of the tables it refers to.",
    "fact": "Each row is an event or a transaction, or a line of one.",
    "history": "Each row is a version of something over time.",
    "entity": "Each row is a thing with its own identity.",
    None: "No likely purpose was found.",
}
# What speaks most against an undecided claim, by the feature that `held_back_by` names. It follows
# "The values fit, but" for a join, and "No two rows have the same value here, but" for a Key.
REASONS = {
    "containment": "some of them are missing from the other table",
    "name_similarity": "the column names differ",
    "names_referenced_table": "the column name does not match the table",
    "range_fit": "their range does not clearly match the other table's",
    "exact_type_match": "the two columns have different types",
    "most_specific": "a smaller table holds them just as well",
    "length_difference": "they differ in length from the other table's",
    "table_size_ratio": "this table has more rows than the other one",
    "dependent_uniqueness": "they repeat less often than a reference usually does",
    "dependent_is_key": "the column already identifies the rows of its own table",
    "key_name": "it is not named like an identifier",
    "first_position": "it leaves out the table's first column",
    "leading": "the table starts with other columns",
    "integer_type": "it does not hold only whole numbers",
    "short_values": "some of its values are long",
    "references": "few other columns seem to point to it",
    "width": "it takes several columns together",
    "redundant": "fewer columns would be enough",
    "inside_association": "it looks like only a part of what identifies a row",
    None: "the signs are too weak to be sure",
}

# Words and names in turn, words first, so that a writer can mark the names.
Text = tuple[str, ...]


def say(words: str, *names: str) -> Text:
    """`words` with a name in place of each `{}`. A `{}` inside a name stays as it is."""
    pairs = zip(words.split("{}"), (*names, ""), strict=True)
    return tuple(part for pair in pairs for part in pair)[:-1]


@dataclass(frozen=True)
class Table:
    """A table or a view, as other places name it. `id` is made here, not by the source."""

    id: str
    name: str


@dataclass(frozen=True)
class SheetKey:
    columns: tuple[str, ...]
    certainty: Certainty


@dataclass(frozen=True)
class SheetJoin:
    """A join seen from one of its two tables."""

    columns: tuple[str, ...]
    other: Table
    other_columns: tuple[str, ...]
    points_out: bool
    certainty: Certainty
    matched: str | None


@dataclass(frozen=True)
class Doubt:
    """What a person should look at: a question, or a problem that a Verdict confirmed."""

    table: Table
    subject: str
    question: Text
    reasons: tuple[Text, ...]


@dataclass(frozen=True)
class Question:
    number: int
    doubt: Doubt
    used_by: int


@dataclass(frozen=True)
class Sheet:
    table: Table
    is_view: bool
    role: AssetRole | None
    role_confirmed: bool
    row_count: int | None
    used_by: int
    keys: tuple[SheetKey, ...]
    joins: tuple[SheetJoin, ...]
    questions: tuple[Question, ...]
    confirmed: tuple[Doubt, ...]
    columns: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Document:
    source_name: str
    run: AnalysisRun
    sheets: tuple[Sheet, ...]
    joins: Counter[Certainty]
    questions: tuple[Question, ...]
    most_used: tuple[Sheet, ...]
    # Checks of possible Keys and joins that failed, each of which can hide one.
    failed_checks: int


Ends = tuple[str, str, frozenset[tuple[str, str]]]


def _ends(
    child: str, child_columns: Sequence[str], parent: str, parent_columns: Sequence[str]
) -> Ends:
    return child, parent, frozenset(zip(child_columns, parent_columns, strict=True))


def _certainty(item: GraphKey | GraphRelationship) -> Certainty | None:
    """None when it is left out: rejected, or undecided and not accepted."""
    if item.decision == "rejected" or item.use is None:
        return None
    if item.use == "accepted":
        return "confirmed"
    if item.use == "declared":
        return "declared"
    return "strong" if (item.confidence or 0.0) >= STRONG_CONFIDENCE else "probable"


def _tables(structure: SnapshotStructure) -> dict[str, Table]:
    """Every asset by its qualified name, in alphabetical order. The schema is left out of the
    names shown when there is only one."""
    names = [a.qualified_name for a in structure.assets]
    one_schema = len({name.partition(".")[0] for name in names}) == 1
    shown = {name: name.partition(".")[2] if one_schema else name for name in names}
    ordered = sorted(names, key=lambda name: (shown[name].casefold(), name))
    return {name: Table(f"t{n}", shown[name]) for n, name in enumerate(ordered, 1)}


def _type(data_type: str) -> str:
    """The column's type without quoted text: DuckDB's enum type lists the values it allows."""
    return re.split(r"[('\"]", data_type)[0].strip() if re.search("['\"]", data_type) else data_type


def _at(table: Table, columns: Sequence[str]) -> str:
    if len(columns) == 1:
        return f"{table.name}.{columns[0]}"
    return f"{table.name} ({', '.join(columns)})"


def _counted(claim: Claim) -> tuple[int, int]:
    """How many distinct values the join's first table has, and how many the other one lacks."""
    counts = claim.evidence.observations
    return int(counts.get("dependent_distinct", 0)), int(counts.get("missing_distinct", 0))


def _matched(claim: Claim, points_out: bool = True) -> str | None:
    distinct, missing = _counted(claim)
    if not distinct:
        return None
    where = "exist in the other table" if points_out else "in the other table exist in this one"
    return f"{distinct - missing:,} of {distinct:,} distinct values {where}."


def _undecided(
    claim: InferredKey | InferredRelationship,
    tables: Mapping[str, Table],
    run: AnalysisRun,
    keys: set[tuple[str, frozenset[str]]],
) -> Doubt:
    features, model = claim.evidence.features, run.config.model
    if isinstance(claim, InferredKey):
        table, subject = tables[claim.asset], ", ".join(claim.columns)
        reason = REASONS[held_back_by(features, model.keys)]
        return Doubt(
            table,
            subject,
            say("Is {} what identifies a row of {}?", subject, table.name),
            (say(f"No two rows have the same value here, but {reason}."),),
        )
    table, other = tables[claim.dependent_asset], tables[claim.referenced_asset]
    here, there = _at(table, claim.dependent_columns), _at(other, claim.referenced_columns)
    lead = "Most of the values fit" if _counted(claim)[1] else "The values fit"
    reasons = [say(f"{lead}, but {REASONS[held_back_by(features, model.relationships)]}.")]
    if matched := _matched(claim):
        reasons.append(say(matched))
    if (claim.referenced_asset, frozenset(claim.referenced_columns)) not in keys:
        reasons.append(say("It is also not certain that {} identifies a row there.", there))
    return Doubt(table, here, say("Does {} point to {}?", here, there), tuple(reasons))


def _finding(finding: Finding, tables: Mapping[str, Table]) -> Doubt:
    """A Finding as a question, with what was counted as the reason."""
    table = tables[finding.asset]
    here = _at(table, finding.columns) if finding.columns else table.name
    other = tables.get(finding.referenced_asset or "", table)
    there = _at(other, finding.referenced_columns) if finding.referenced_columns else other.name
    counts = Counter({k: int(v) for k, v in finding.evidence.observations.items()})
    rows = counts["row_count"]
    distinct, missing = _counted(finding)
    lacks = say("Why does {} hold values that {} does not have?", here, other.name)
    lacking = f"{missing:,} of {distinct:,} distinct values are missing there."
    reasons: list[Text]
    match finding.finding:
        case "orphaned_values":
            question, reasons = lacks, [say(lacking)]
        case "declared_relationship_violated":
            reasons = [say("The database declares this join.")]
            if missing:
                question = lacks
                reasons.append(say(lacking))
            else:
                question = say("Does {} point to {}?", here, there)
                reasons.append(say("The two sides could not be compared."))
        case "declared_key_violated":
            empty = counts["rows_with_null"]
            repeated = rows - counts["distinct_count"] - empty
            question = say("Should {} identify each row of {}?", here, table.name)
            reasons = [
                say("The database declares it as a Key."),
                say(f"Rows that repeat a value: {repeated:,}. Rows with an empty one: {empty:,}."),
            ]
        case "asset_without_key":
            question = say("What identifies a row of {}? Is the table still used?", table.name)
            reasons = [
                say(
                    "No column or group of columns was found that is different in every row."
                    if rows
                    else "The table is empty, so there was nothing to work it out from."
                )
            ]
        case "dead_column":
            question = say("Is {} still used?", here)
            empty = counts["null_count"]
            reasons = [
                say(
                    f"It is empty in all {rows:,} rows."
                    if empty
                    else f"It holds the same value in all {rows:,} rows."
                )
            ]
        case "suspicious_declared_link":
            question = say("Is the declared join from {} to {} right?", here, there)
            reasons = []
            if counts["low_containment"]:
                reasons.append(say(lacking))
            if counts["type_mismatch"]:
                reasons.append(say("The two sides hold different types of value."))
            if repeated := counts["parent_repeated_rows"]:
                reasons.append(say(f"Rows of {{}} that repeat a value: {repeated:,}.", other.name))
        case "duplicated_attribute":
            question = say("Is {} a copy of {}?", here, there)
            reasons = [say(f"The two are equal in all {counts['joined_rows']:,} joined rows.")]
        case "history_gap_or_overlap":
            entity, start, end = finding.columns
            question = say("Are the gaps or overlaps in the history in {} expected?", table.name)
            reasons = [
                say("For each {}, a period runs from {} to {}.", entity, start, end),
                say(
                    f"Of {counts['interval_count']:,} periods, {counts['overlap_count']:,} overlap"
                    f" another one and {counts['gap_count']:,} leave a gap."
                ),
            ]
        case "denormalized_columns":
            decides, *decided = finding.columns
            question = say(
                "In {}, does {} decide what is in {}?", table.name, decides, ", ".join(decided)
            )
            here = _at(table, [decides])
            reasons = [
                say(f"It does in {rows - counts['violating_rows']:,} of {rows:,} rows."),
                say("If that is meant, these columns may belong in a table of their own."),
            ]
        case _:
            assert_never(finding.finding)
    return Doubt(table, here, question, tuple(reasons))


def by_use(doubts: Sequence[Doubt], used_by: Mapping[Table, int]) -> tuple[Question, ...]:
    """The open questions, numbered: those about the most used tables first, then by table."""
    ordered = sorted(doubts, key=lambda d: (-used_by.get(d.table, 0), d.table.name.casefold()))
    return tuple(Question(n, d, used_by.get(d.table, 0)) for n, d in enumerate(ordered, 1))


def build_document(
    source_name: str,
    structure: SnapshotStructure,
    graph: SchemaGraph,
    run: AnalysisRun,
    claims: Sequence[Claim],
    decisions: Mapping[UUID, Decision],
) -> Document:
    """`claims` are the run's selected and undecided ones, and `decisions` the Verdict that
    counts for each claim that has one."""
    tables = _tables(structure)
    primary = {(k.asset, k.columns) for k in structure.keys if k.kind == "primary"}
    rank = list(CERTAINTY)
    by_id = {c.id: c for c in claims}

    sheet_keys: dict[str, list[SheetKey]] = defaultdict(list)
    for key in sorted(graph.keys, key=lambda k: (k.asset, k.columns) not in primary):
        if certainty := _certainty(key):
            sheet_keys[key.asset].append(SheetKey(key.columns, certainty))
    keys = {(asset, frozenset(k.columns)) for asset, mine in sheet_keys.items() for k in mine}
    rejected_keys = {
        (k.asset, frozenset(k.columns)) for k in graph.keys if k.decision == "rejected"
    }

    sheet_joins: dict[str, list[SheetJoin]] = defaultdict(list)
    users: dict[str, set[str]] = defaultdict(set)
    joined: set[Ends] = set()
    joins: Counter[Certainty] = Counter()
    for r in graph.relationships:
        certainty = _certainty(r)
        # A rejected Key takes its joins with it, as in `analyze` (ticket 017).
        if certainty is None or (
            r.use == "selected" and (r.parent_asset, frozenset(r.parent_columns)) in rejected_keys
        ):
            continue
        joins[certainty] += 1
        joined.add(_ends(r.child_asset, r.child_columns, r.parent_asset, r.parent_columns))
        claimed = by_id.get(r.claim_id) if r.claim_id else None
        out, into = (_matched(claimed, out) if claimed else None for out in (True, False))
        child, parent = tables[r.child_asset], tables[r.parent_asset]
        sheet_joins[r.child_asset].append(
            SheetJoin(r.child_columns, parent, r.parent_columns, True, certainty, out)
        )
        if r.child_asset != r.parent_asset:
            users[r.parent_asset].add(r.child_asset)
            sheet_joins[r.parent_asset].append(
                SheetJoin(r.parent_columns, child, r.child_columns, False, certainty, into)
            )
    settled = {(child, frozenset(c for c, _ in pairs)) for child, _, pairs in joined}

    def moot(claim: Finding | InferredKey | InferredRelationship) -> bool:
        """Whether a Verdict or a declaration has already answered the question."""
        if isinstance(claim, InferredKey):
            mine = set(claim.columns)
            return any(
                asset == claim.asset and (mine <= other or mine >= other) for asset, other in keys
            )
        if isinstance(claim, InferredRelationship):
            referenced = (claim.referenced_asset, frozenset(claim.referenced_columns))
            dependent = (claim.dependent_asset, frozenset(claim.dependent_columns))
            return dependent in settled or referenced in rejected_keys
        if claim.finding == "asset_without_key":
            return claim.asset in sheet_keys
        if claim.referenced_asset is None:
            return False
        if claim.finding == "duplicated_attribute":  # its columns are not those of the join
            between = (claim.asset, claim.referenced_asset)
            return not any(ends[:2] == between for ends in joined)
        ends = _ends(claim.asset, claim.columns, claim.referenced_asset, claim.referenced_columns)
        return ends not in joined

    doubts: list[Doubt] = []
    confirmed: dict[Table, list[Doubt]] = defaultdict(list)
    for claim in claims:
        decision = decisions.get(claim.id)
        if claim.kind == "role" or decision == "reject" or moot(claim):
            continue
        if isinstance(claim, Finding):
            doubt = _finding(claim, tables)
            (confirmed[doubt.table] if decision else doubts).append(doubt)
        elif claim.tier == "undecided":
            doubts.append(_undecided(claim, tables, run, keys))

    used_by = {tables[name]: len(mine) for name, mine in users.items()}
    questions = by_use(doubts, used_by)
    asked: dict[Table, list[Question]] = defaultdict(list)
    for question in questions:
        asked[question.doubt.table].append(question)
    assets = {a.qualified_name: a for a in structure.assets}
    graphed = {a.name: a for a in graph.assets}
    sheets = tuple(
        Sheet(
            table=table,
            is_view=assets[name].kind != "table",
            role=graphed[name].role,
            role_confirmed=(
                (role := graphed[name].claim_id) is not None and decisions.get(role) == "accept"
            ),
            row_count=graphed[name].row_count,
            used_by=used_by.get(table, 0),
            keys=tuple(sheet_keys[name]),
            joins=tuple(
                sorted(
                    sheet_joins[name],
                    key=lambda j: (not j.points_out, rank.index(j.certainty), j.other.name),
                )
            ),
            questions=tuple(asked[table]),
            confirmed=tuple(confirmed[table]),
            columns=tuple((c.name, _type(c.data_type)) for c in assets[name].columns),
        )
        for name, table in tables.items()
    )
    return Document(
        source_name=source_name,
        run=run,
        sheets=sheets,
        joins=joins,
        questions=questions,
        most_used=tuple(
            sorted((s for s in sheets if s.used_by), key=lambda s: -s.used_by)[:MOST_USED]
        ),
        failed_checks=graph.coverage.failed if graph.coverage else 0,
    )
