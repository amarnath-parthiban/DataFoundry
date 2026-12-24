"""Relational generation: a Gaussian copula per table, or independent marginals as the baseline
(tickets 101 and 104, ADR 0007).

Every table keeps its source row count, or that count times the scale where its rule scales it
(issue 57). Key columns get fresh surrogate values. A foreign key
copies the referenced values of a generated parent row: the driving Relationship of each table
hands out the source's children-per-parent counts, shuffled over the generated parents; every
other foreign key gets its own counts the same way, shuffled over the rows (issue 56). Of
several Relationships from the same columns, the one with the nearest parent fills them. Every
other modelled column has its own empirical distribution, fitted on the rows that are not held
out, and is read at a uniform position. The copula draws those positions jointly, with the
correlation of the columns' normal scores; the baseline draws them independently. A number,
date or time column whose fitted values all differ stays unique: its repeats are drawn again
(issue 53). In the copula, a date column that is never before another date column of its table
in any fitted row keeps its own draw, except in rows where that draw falls before the latest of
those starts: there it becomes that start plus a non-negative gap, or swaps draws with a row
that can take it, so the order holds in every row (issue 62). Where a parent's date is never
after a child's in any fitted row, the copula's finished child rows are dealt out again over
their foreign keys, whole, so that as many as can be follow that order; no value changes
(ADR 0022). All randomness comes from numpy
PCG64 streams seeded by (seed, table, purpose), so the output depends only on the inputs.
"""

import heapq
import math
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from functools import reduce
from uuid import UUID

import numpy as np
from scipy.special import ndtr, ndtri
from scipy.stats import rankdata

from data_mirage.domain.model import (
    Blueprint,
    Column,
    GeneratedTable,
    GenerationConfig,
    Key,
    Method,
    Relationship,
    SourceTable,
    Table,
    TableRule,
    TableSummary,
    TextClass,
)
from data_mirage.domain.text import classify, generate_text

# Purposes of the random streams, one per (seed, table, purpose, column).
_SPLIT, _DRIVE, _KEYS, _LINKS, _COLUMN, _COPULA, _UNIQUE, _ORDER, _DEAL = range(9)
_EPOCH = datetime(1970, 1, 1)
_UNIX_DAY = _EPOCH.toordinal()
_UNORDERED = (bytes, bytearray, memoryview, list, dict, tuple)
# A number, date or time column whose non-null fitted values all differ, over at least this
# many, is generated as unique (ticket 101, amended for issue 53).
UNIQUE_MIN_ROWS = 2
# Per row, at most this many random draws to replace a unique column's repeats, then this
# many evenly spaced quantiles read once the draws stop finding unused values.
_REDRAWS = 16
_SWEEP = 4
# Per row, at most this many random trades to make a Key of foreign keys unique.
_TRADES = 64
# A date or datetime column never before another of its kind in any fitted row where both have
# a value, over at least this many rows, is generated after it (ticket 101, issue 62).
ORDER_MIN_ROWS = 2

# A date column that another is never before: (None, column) in the same table, or
# (Relationship, the parent's column) across a Relationship to another table.
type Start = tuple[Relationship | None, str]
# A start and the column never before it (issue 62).
type Ordering = tuple[Relationship | None, str, str]


class GenerationError(Exception):
    """Generation cannot go on. Messages name structure, never values."""


class IntegrityError(GenerationError):
    """Generated data broke a Key or a Relationship: a bug in Data Mirage (ticket 103)."""


@dataclass(frozen=True)
class Generated:
    tables: tuple[GeneratedTable, ...]
    summaries: tuple[TableSummary, ...]
    keys: tuple[Key, ...]
    relationships: tuple[Relationship, ...]
    # Per table, the source row positions the generators were fitted on; the rest is held out.
    fitted: Mapping[str, tuple[int, ...]]
    # Per table, the scale its rule gives it, 1 where it keeps the source's row count (issue 57).
    scales: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class _Plan:
    """How one table's keys and foreign keys are filled; decided from structure alone."""

    primary: Key | None
    keys: tuple[Key, ...]
    driving: Relationship | None
    others: tuple[Relationship, ...]
    grouped: bool  # the primary Key holds the driving foreign key, so rows group by parent

    @property
    def linked(self) -> set[str]:
        used = [self.driving, *self.others] if self.driving else list(self.others)
        return {column for r in used for column in r.child_columns}

    @property
    def joint(self) -> tuple[Relationship, ...]:
        """The other foreign keys inside a grouped primary Key with no column of its own, as in
        a junction table: drawn without replacement per group, so the Key stays unique."""
        key_columns = set(self.primary.columns) if self.primary else set()
        if not self.grouped or key_columns - self.linked:
            return ()
        return tuple(r for r in self.others if set(r.child_columns) <= key_columns)


@dataclass(frozen=True)
class _Marginal:
    """A fitted column, read at uniform positions in [0, 1). Nulls take the bottom
    `null_rate` of the range, so the copula can tie a column's nulls to other columns."""

    method: Method
    null_rate: float
    score: Callable[[object], float]  # orders non-null values the way `invert` does
    invert: Callable[[np.ndarray], list[object]]

    def sample(self, u: np.ndarray) -> list[object]:
        rest = np.clip((u - self.null_rate) / (1 - self.null_rate), 0, np.nextafter(1, 0))
        drawn = self.invert(rest)
        nulls = (u < self.null_rate).tolist()
        return [None if null else v for null, v in zip(nulls, drawn, strict=True)]


@dataclass(frozen=True)
class _Gap:
    """The non-negative gaps between a date column and the latest of its starts in the fitted
    rows (issue 62), read where the column's own draw falls before that start."""

    starts: tuple[Start, ...]
    gaps: np.ndarray  # sorted
    decode: Callable[[float], object]
    kind: type  # date or datetime
    # The gaps of the fitted rows whose latest start falls on each weekday, sorted, for the
    # weekdays with enough of them: an order placed on a Friday ships on a weekday after it.
    by_weekday: Mapping[int, np.ndarray]

    def offsets(self, u: np.ndarray, latest: np.ndarray) -> np.ndarray:
        """Each row's gap, read at `u` among the gaps of its latest start's weekday, or of all
        fitted rows."""
        found = np.asarray(_at(self.gaps, u), dtype=float)
        weekday = weekdays(latest, self.kind)
        for day, ordered in self.by_weekday.items():
            rows = np.flatnonzero(weekday == day)
            found[rows] = _at(ordered, u[rows])
        return found


def generate(
    blueprint: Blueprint, source: Mapping[str, SourceTable], config: GenerationConfig
) -> Generated:
    tables = sorted(blueprint.tables, key=lambda t: t.name)
    scales = {t.name: scale_of(config, t.name) for t in tables}
    relationships = usable_relationships(blueprint)
    keys = usable_keys(blueprint, relationships)
    plans = {t.name: _plan(t, keys, relationships) for t in tables}
    rows, drives = _settle(tables, plans, source, scales, config.seed)
    values: dict[str, dict[str, list[object]]] = {t.name: {} for t in tables}
    methods: dict[str, dict[str, Method]] = {t.name: {} for t in tables}
    texts: dict[str, dict[str, TextClass]] = {t.name: {} for t in tables}
    links: list[tuple[Relationship, np.ndarray]] = []
    fit_rows: dict[str, tuple[int, ...]] = {}

    for index, table in enumerate(tables):
        plan = plans[table.name]
        stream = _streams(config.seed, index)
        drive = drives.get(table.name)
        if plan.driving and drive is not None:  # both or neither; the check narrows the type
            links.append((plan.driving, drive))
        _fill_keys(table, plan, source[table.name], rows[table.name], drive, stream(_KEYS), values)
        links.extend(_link_others(plan, source, rows, drive, stream(_LINKS)))
        for name in values[table.name]:
            methods[table.name][name] = "key"

    _copy_links(links, values, methods)

    for index, table in enumerate(tables):
        stream = _streams(config.seed, index)
        n = rows[table.name]
        fit = _fit_rows(source[table.name].rows, config.holdout_share, stream(_SPLIT))
        fit_rows[table.name] = tuple(fit)
        modelled: dict[str, tuple[_Marginal, list[object], int]] = {}
        for position, column in enumerate(table.columns):
            if column.name in values[table.name]:
                continue
            seen = source[table.name].columns.get(column.name)
            fitted = [seen[i] for i in fit] if seen is not None else []
            marginal = _fit(column, fitted, config)
            if isinstance(marginal, _Marginal):
                modelled[column.name] = (marginal, fitted, position)
                continue
            values[table.name][column.name], text = _unmodelled(
                marginal, column, fitted, n, config.rare_label_min_rows, stream(_COLUMN, position)
            )
            methods[table.name][column.name] = marginal
            if text is not None:
                texts[table.name][column.name] = text
        gaps = (
            {}  # the baseline stays independent marginals
            if config.generator == "independent_marginals"
            else _gaps(table.name, modelled, source, fit, config.rare_label_min_rows)
        )
        uniforms = _uniforms(modelled, n, len(fit), config, stream)
        for name in [*(c for c in modelled if c not in gaps), *gaps]:  # each start first
            marginal, fitted, position = modelled[name]
            drawn = marginal.sample(uniforms[name])
            if unique := unique_rule(marginal.method, fitted):
                drawn = _without_repeats(drawn, marginal, stream(_UNIQUE, position))
            if name in gaps:
                latest = latest_start(gaps[name].starts, values, table.name, {})
                drawn = _repaired(drawn, gaps[name], latest, unique, stream(_ORDER, position))
            values[table.name][name] = drawn
            methods[table.name][name] = marginal.method

    if config.generator != "independent_marginals":  # the baseline stays unordered
        _order_links(tables, values, methods, source, fit_rows, relationships, config.seed)
    return Generated(
        tables=tuple(
            GeneratedTable(t.name, {c.name: values[t.name][c.name] for c in t.columns})
            for t in tables
        ),
        summaries=tuple(
            TableSummary(
                name=t.name,
                rows=rows[t.name],
                columns={c.name: methods[t.name][c.name] for c in t.columns},
                reasons={
                    c.name: _reason(c)
                    for c in t.columns
                    if methods[t.name][c.name] == "not_generated"
                },
                text_classes=texts[t.name],
            )
            for t in tables
        ),
        keys=keys,
        relationships=relationships,
        fitted=fit_rows,
        scales=scales,
    )


def usable_relationships(blueprint: Blueprint) -> tuple[Relationship, ...]:
    """Relationships between known tables over known, supported columns, deduplicated."""
    tables = {t.name: t for t in blueprint.tables}

    def usable(table: str, columns: tuple[str, ...]) -> bool:
        known = tables.get(table)
        return known is not None and all(
            (c := known.column(name)) is not None and c.supported for name in columns
        )

    kept = {
        r
        for r in blueprint.relationships
        if r.child_columns
        and len(r.child_columns) == len(r.parent_columns)
        and usable(r.child, r.child_columns)
        and usable(r.parent, r.parent_columns)
    }
    return tuple(sorted(kept, key=lambda r: (r.child, r.child_columns, r.parent, r.parent_columns)))


def usable_keys(blueprint: Blueprint, relationships: Sequence[Relationship]) -> tuple[Key, ...]:
    """Keys over supported columns, plus every referenced column set, which must be unique."""
    tables = {t.name: t for t in blueprint.tables}
    found: dict[tuple[str, frozenset[str]], Key] = {}
    wanted = [
        *blueprint.keys,
        *(Key(table=r.parent, columns=r.parent_columns) for r in relationships),
    ]
    for key in wanted:
        table = tables.get(key.table)
        if table is None or not key.columns:
            continue
        if not all((c := table.column(n)) is not None and c.supported for n in key.columns):
            continue
        identity = (key.table, frozenset(key.columns))
        if identity not in found or (key.primary and not found[identity].primary):
            found[identity] = key
    return tuple(sorted(found.values(), key=lambda k: (k.table, not k.primary, k.columns)))


def table_rules(blueprint: Blueprint, keep: Collection[str] = ()) -> dict[str, TableRule]:
    """Each table's row-count rule under a scale (ticket 101, amended for issue 57). Tables
    `keep` names and lookups keep the source's count; entities and facts scale, and so does a
    table without a role claim. A junction or history table scales when a table it references
    scales, so each parent row keeps the source's pairings or versions per row."""
    names = {t.name for t in blueprint.tables}
    if unknown := sorted(set(keep) - names):
        raise GenerationError(f"--keep names no table of the run: {', '.join(unknown)}.")
    rules: dict[str, TableRule] = {}
    for name in sorted(names):
        role = blueprint.roles.get(name)
        if name in keep:
            rules[name] = TableRule(rule="keep", reason="keep_option")
        elif role is None:
            rules[name] = TableRule(rule="scale", reason="no_role")
        else:
            scaled = role in ("entity", "fact")
            rules[name] = TableRule(rule="scale" if scaled else "keep", reason=role)
    links = [(r.child, r.parent) for r in usable_relationships(blueprint) if r.child != r.parent]
    changed = True
    while changed:  # a junction or history table can reference another one
        changed = False
        for child, parent in links:
            was = rules[child]
            follows = was.reason in ("junction", "history") and was.rule == "keep"
            if follows and rules[parent].rule == "scale":
                rules[child] = TableRule(rule="scale", reason=was.reason)
                changed = True
    return rules


def scale_of(config: GenerationConfig, table: str) -> float:
    """The scale a table's rule gives it: 1 when it keeps the source's row count."""
    rule = config.table_rules.get(table)
    return 1.0 if rule is not None and rule.rule == "keep" else config.scale


def scaled_rows(rows: int, scale: float) -> int:
    """The source's rows times the scale. A table with rows keeps at least one, so a smaller
    copy still has parents for its children."""
    return max(min(rows, 1), round(rows * scale))


def _plan(table: Table, keys: Sequence[Key], relationships: Sequence[Relationship]) -> _Plan:
    own_keys = tuple(k for k in keys if k.table == table.name)
    primary = next((k for k in own_keys if k.primary), own_keys[0] if own_keys else None)
    key_columns = set(primary.columns) if primary else set()
    outgoing = [r for r in relationships if r.child == table.name]
    in_key = [r for r in outgoing if set(r.child_columns) <= key_columns]
    # The widest drives, the first of equals: a narrower one over its columns would drop it, and
    # a composite link to a junction would then pair values the junction lacks (issue #148).
    driving = max(in_key or outgoing, key=lambda r: len(r.child_columns), default=None)
    driving = driving and _nearest(driving, relationships)
    others: list[Relationship] = []
    covered = set(driving.child_columns) if driving else set()
    # Widest first; a Relationship over columns already filled is implied or conflicting, and
    # the integrity check reports it either way.
    for r in sorted(
        (r for r in outgoing if r != driving),
        key=lambda r: (-len(r.child_columns), r.child_columns),
    ):
        if covered.isdisjoint(r.child_columns):
            others.append(_nearest(r, relationships))
            covered |= set(r.child_columns)
    return _Plan(
        primary=primary,
        keys=own_keys,
        driving=driving,
        others=tuple(others),
        grouped=bool(in_key),
    )


def _nearest(link: Relationship, relationships: Sequence[Relationship]) -> Relationship:
    """`link`, or the Relationship from the same columns whose parent leads on to `link`'s: an
    email's person before the business entity that person is. Values copied from the nearer
    parent are in the farther one too, not the other way round. A parent that leads back to
    `link`'s own columns is passed over, as each would wait for the other's values."""
    start = (link.child, link.child_columns)
    nearest, reached = link, _reached(link, relationships)
    for r in relationships:
        if (r.child, r.child_columns) == start:
            further = _reached(r, relationships)
            if further > reached and start not in further:
                nearest, reached = r, further
    return nearest


def _reached(
    link: Relationship, relationships: Sequence[Relationship]
) -> set[tuple[str, tuple[str, ...]]]:
    """The columns `link` references, those they reference in turn, and so on."""
    found: set[tuple[str, tuple[str, ...]]] = set()
    pending = [link]
    while pending:
        r = pending.pop()
        end = (r.parent, r.parent_columns)
        if end not in found:
            found.add(end)
            pending += [n for n in relationships if (n.child, n.child_columns) == end]
    return found


def _streams(seed: int, table: int) -> Callable[..., np.random.Generator]:
    def stream(purpose: int, extra: int = 0) -> np.random.Generator:
        return np.random.default_rng([seed, table, purpose, extra])

    return stream


def key_tuples(
    columns: Mapping[str, Sequence[object]], names: Sequence[str]
) -> list[tuple[str | None, ...]]:
    """Value tuples as text, nulls kept, so a child matches its parent across types: an
    inferred Relationship can join an integer column to a text one."""
    return [
        tuple(None if v is None else str(v) for v in t)
        for t in zip(*(columns[n] for n in names), strict=True)
    ]


def parent_rows(
    relationship: Relationship,
    parent: Mapping[str, Sequence[object]],
    child: Mapping[str, Sequence[object]],
) -> np.ndarray:
    """The parent row each child row references: -1 where its foreign key is null or matches
    no parent, the first match where parent values repeat."""
    first: dict[tuple[str | None, ...], int] = {}
    for i, values in enumerate(key_tuples(parent, relationship.parent_columns)):
        first.setdefault(values, i)
    return np.asarray(
        [
            -1 if None in values else first.get(values, -1)
            for values in key_tuples(child, relationship.child_columns)
        ],
        dtype=np.int64,
    )


def _settle(
    tables: Sequence[Table],
    plans: Mapping[str, _Plan],
    source: Mapping[str, SourceTable],
    scales: Mapping[str, float],
    seed: int,
) -> tuple[dict[str, int], dict[str, np.ndarray]]:
    """Each table's generated row count, and the parent row of each of its rows along its
    driving Relationship. A table has its source's rows times its scale, except that one whose
    driving parent has the same scale takes the children its generated parents draw (issue
    57), once its parents' counts are settled. A junction's parent row never gets more children
    than there are pairs to give it, so its Key holds even where its other parent shrank.
    Tables whose driving Relationships form a ring keep the scaled count, as do the tables
    below them."""
    rows = {t.name: scaled_rows(source[t.name].rows, scales[t.name]) for t in tables}
    index = {t.name: i for i, t in enumerate(tables)}
    driving = {name: plan.driving for name, plan in plans.items() if plan.driving}
    needs = {n: {r.parent for r in (d, *plans[n].joint)} - {n} for n, d in driving.items()}
    drives: dict[str, np.ndarray] = {}
    waiting = set(driving)
    while waiting:
        ready = sorted(n for n in waiting if not needs[n] & waiting)
        for name in ready or sorted(waiting):
            parent = driving[name].parent
            follow = bool(ready) and parent != name and scales[parent] == scales[name]
            rng = _streams(seed, index[name])(_DRIVE)
            drive = _drive(driving[name], source, rows, rng, follow)
            if joint := plans[name].joint:
                space = math.prod(rows[r.parent] for r in joint)
                counts = np.bincount(drive[drive >= 0], minlength=rows[parent])
                if (counts > space).any():
                    drive = _parent_rows(np.minimum(counts, space), int((drive < 0).sum()))
            drives[name], rows[name] = drive, len(drive)
            waiting.discard(name)
    return rows, drives


def _drive(
    relationship: Relationship,
    source: Mapping[str, SourceTable],
    rows: Mapping[str, int],
    rng: np.random.Generator,
    follow: bool = False,
) -> np.ndarray:
    """A parent row per child row (-1 for null): the source's children-per-parent counts,
    shuffled over the generated parents. Children whose parent is missing in the source go to
    random parents; grouped rows stay contiguous. When a scale changes the parent's row count
    (issue 57), the generated parents draw their counts from the source's, whole copies first,
    then without replacement. With `follow` those are the children, and nulls grow with the
    parents; otherwise the children are drawn the same way to the child's row count, nulls
    keeping their share."""
    child = key_tuples(source[relationship.child].columns, relationship.child_columns)
    parents = key_tuples(source[relationship.parent].columns, relationship.parent_columns)
    nulls = sum(None in t for t in child)
    present = Counter(t for t in child if None not in t)
    seen: set[tuple[object, ...]] = set()
    counts = []
    for parent in parents:
        counts.append(0 if parent in seen or None in parent else present.get(parent, 0))
        seen.add(parent)
    shuffled = rng.permutation(np.asarray(counts, dtype=np.int64))
    orphans = len(child) - nulls - int(shuffled.sum())
    if orphans and len(shuffled):
        np.add.at(shuffled, rng.integers(0, len(shuffled), orphans), 1)
    else:
        nulls += orphans
    parent_count, child_count = rows[relationship.parent], rows[relationship.child]
    if parent_count == len(shuffled) and (follow or child_count == len(child)):
        return _parent_rows(shuffled, nulls)
    drawn = rng.permutation(_resample(shuffled, parent_count, rng))
    if follow:
        return _parent_rows(drawn, round(nulls * parent_count / len(shuffled)))
    nulls = round(nulls * child_count / len(child)) if parent_count and child else child_count
    # Every drawn parent childless: the children spread over all of them.
    picks = np.repeat(np.arange(parent_count), drawn) if drawn.sum() else np.arange(parent_count)
    spread = np.bincount(_resample(picks, child_count - nulls, rng), minlength=parent_count)
    return _parent_rows(spread, nulls)


def _parent_rows(counts: np.ndarray, nulls: int) -> np.ndarray:
    """Each parent's index once per child it gets, in parent order, then -1 per null."""
    return np.concatenate(
        [np.repeat(np.arange(len(counts)), counts), np.full(nulls, -1, dtype=np.int64)]
    )


def _resample(values: np.ndarray, size: int, rng: np.random.Generator) -> np.ndarray:
    """`size` entries of `values`: whole copies, then a sample without replacement for the
    rest. `values` itself when the sizes match; empty only when `size` is 0."""
    if size == len(values):
        return values
    whole, rest = divmod(size, len(values))
    return np.concatenate([np.tile(values, whole), rng.choice(values, rest, replace=False)])


def _fill_keys(
    table: Table,
    plan: _Plan,
    source: SourceTable,
    n: int,
    drive: np.ndarray | None,
    rng: np.random.Generator,
    values: dict[str, dict[str, list[object]]],
) -> None:
    """Fresh surrogate values for key columns that no foreign key fills."""
    linked = plan.linked
    for key in plan.keys:
        for name in key.columns:
            if name in linked or name in values[table.name]:
                continue
            column = table.column(name)
            assert column is not None
            seen = [v for v in source.columns.get(name, ()) if v is not None]
            in_group = plan.grouped and key == plan.primary and drive is not None
            values[table.name][name] = _surrogates(
                column, seen, n, drive if in_group else None, rng
            )


def _surrogates(
    column: Column,
    seen: Sequence[object],
    n: int,
    groups: np.ndarray | None,
    rng: np.random.Generator,
) -> list[object]:
    sample = seen[0] if seen else None
    if isinstance(sample, UUID) or (sample is None and column.family == "uuid"):
        return [UUID(bytes=rng.bytes(16), version=4) for _ in range(n)]
    if isinstance(sample, str) or (sample is None and column.family == "text"):
        shortest = min((len(v) for v in seen if isinstance(v, str)), default=1)
        return _unique_strings(n, max(shortest, 1), rng)
    if isinstance(sample, bytes) or (sample is None and column.family == "binary"):
        return [str(s).encode() for s in _unique_strings(n, 1, rng)]
    if groups is not None and len(groups):
        # Numbered within each parent's rows, as line numbers are within an order.
        positions = np.arange(n)
        starts = np.maximum.accumulate(
            np.where(np.r_[True, groups[1:] != groups[:-1]], positions, 0)
        )
        return [int(v) for v in positions - starts + 1]
    return list(range(1, n + 1))


def _unique_strings(n: int, width: int, rng: np.random.Generator) -> list[object]:
    while 26**width < n:
        width += 1
    out: list[object] = []
    for number in rng.permutation(n).tolist():
        letters = []
        for _ in range(width):
            number, digit = divmod(number, 26)
            letters.append(chr(65 + digit))
        out.append("".join(reversed(letters)))
    return out


def _link_others(
    plan: _Plan,
    source: Mapping[str, SourceTable],
    rows: Mapping[str, int],
    drive: np.ndarray | None,
    rng: np.random.Generator,
) -> list[tuple[Relationship, np.ndarray]]:
    """Parents for the non-driving foreign keys, each with the source's children-per-parent
    counts shuffled over the rows. Those inside a grouped primary Key with no column of its own
    are drawn without replacement per group, so the Key stays unique; repeats in any other Key
    that foreign keys alone fill are traded away."""
    joint = plan.joint
    links: list[tuple[Relationship, np.ndarray]] = []
    if joint and drive is not None:
        links.extend(zip(joint, _joint_parents(joint, source, rows, drive, rng), strict=True))
    for relationship in plan.others:
        if relationship not in joint:
            links.append((relationship, rng.permutation(_drive(relationship, source, rows, rng))))
    if plan.driving and drive is not None:
        _unique_links(plan.keys, [(plan.driving, drive), *links], rng)
    return links


def _unique_links(
    keys: Sequence[Key],
    links: Sequence[tuple[Relationship, np.ndarray]],
    rng: np.random.Generator,
) -> None:
    """Trade away, in place, the repeats in each Key that two or more foreign keys fill alone.
    A Key without repeats is left as drawn. The first link stays, as the rows are grouped by
    it, and so does each link of a Key already done, so that Key keeps holding."""
    settled = {0}
    for key in sorted(keys, key=lambda k: len(k.columns)):
        inside = [i for i, (r, _) in enumerate(links) if set(r.child_columns) <= set(key.columns)]
        free = [i for i in inside if i not in settled]
        filled = {c for i in inside for c in links[i][0].child_columns}
        if len(inside) > 1 and free and filled == set(key.columns):
            settled.update(inside)
            picks = links[free[-1]][1]
            rest = zip(*(links[i][1].tolist() for i in inside if i != free[-1]), strict=True)
            picks[:] = _trade_repeats(picks.tolist(), list(rest), rng)


def _trade_repeats(
    parents: list[int], rest: Sequence[tuple[int, ...]], rng: np.random.Generator
) -> list[int]:
    """`parents` with each row that repeats another's parent and `rest` trading its parent with a
    random row's, so every parent keeps its children and nulls (-1), which never repeat, stay."""
    used: Counter[tuple[int, ...]] = Counter()

    def count(row: int, by: int) -> None:
        if parents[row] >= 0 and min(rest[row]) >= 0:
            used[(parents[row], *rest[row])] += by

    for row in range(len(parents)):
        count(row, 1)
    repeats = [row for row in range(len(parents)) if used[(parents[row], *rest[row])] > 1]
    # shortcut: random trades run out on a Key close to every pair of a large table's parents,
    # upgrade to an exact assignment if a source needs one; the integrity check reports it.
    for _ in range(_TRADES * len(parents)):
        while repeats and used[(parents[repeats[-1]], *rest[repeats[-1]])] < 2:
            repeats.pop()
        if not repeats:
            break
        row, other = repeats[-1], int(rng.integers(len(parents)))
        if used[(parents[other], *rest[row])]:
            continue
        for r in (row, other):
            count(r, -1)
        parents[row], parents[other] = parents[other], parents[row]
        for r in (row, other):
            count(r, 1)
        repeats.append(other)  # it may repeat another row now
    return parents


def _joint_parents(
    joint: Sequence[Relationship],
    source: Mapping[str, SourceTable],
    rows: Mapping[str, int],
    drive: np.ndarray,
    rng: np.random.Generator,
) -> list[np.ndarray]:
    sizes = [rows[r.parent] for r in joint]
    space = int(np.prod(sizes, dtype=object))
    out = [np.full(len(drive), -1, dtype=np.int64) for _ in joint]
    if space == 0 or not len(drive):  # an empty table, as a small scale can leave a junction
        return out
    # One parent besides the driving one, as in a junction table: weight each group's draw by
    # the children each parent has still to get, so its children-per-parent shape is kept.
    # shortcut: two or more such parents draw uniformly, upgrade if a benchmark needs them.
    left = None
    if len(joint) == 1:
        target = _drive(joint[0], source, rows, rng)
        left = np.bincount(target[target >= 0], minlength=space).astype(float)
    starts = np.flatnonzero(np.r_[True, drive[1:] != drive[:-1]]).tolist()
    for start, end in zip(starts, [*starts[1:], len(drive)], strict=True):
        k = int(end - start)
        if space < 2**62:
            take = min(k, space)
            weights = None if left is None else np.maximum(left, 0) + 1e-9
            p = None if weights is None else weights / weights.sum()
            picks = rng.choice(space, size=take, replace=False, p=p)
            if left is not None:
                left[picks] -= 1
            if k > take:
                picks = np.concatenate([picks, rng.integers(0, space, k - take)])
            for i, index in enumerate(np.unravel_index(picks, sizes)):
                out[i][start:end] = index
        else:
            for i, size in enumerate(sizes):
                out[i][start:end] = rng.integers(0, size, k)
    return out


def _copy_links(
    links: list[tuple[Relationship, np.ndarray]],
    values: dict[str, dict[str, list[object]]],
    methods: dict[str, dict[str, Method]],
) -> None:
    """Copy each parent's referenced values. A referenced column that is itself a foreign key
    is copied first, so the order follows the Relationships; only a cycle of those stops it."""
    pending = list(links)
    while pending:
        ready = [p for p in pending if all(c in values[p[0].parent] for c in p[0].parent_columns)]
        if not ready:
            names = "; ".join(r.describe() for r, _ in pending)
            raise GenerationError(f"Foreign keys reference each other in a cycle: {names}.")
        for relationship, picks in ready:
            for child, parent in zip(
                relationship.child_columns, relationship.parent_columns, strict=True
            ):
                referenced = values[relationship.parent][parent]
                values[relationship.child][child] = [
                    None if i < 0 else referenced[i] for i in picks.tolist()
                ]
                methods[relationship.child][child] = "foreign_key"
        pending = [p for p in pending if all(p is not r for r in ready)]


def _fit_rows(n: int, holdout_share: float, rng: np.random.Generator) -> list[int]:
    """Row positions the generators are fitted on; the rest is the privacy holdout."""
    keep = max(n - int(n * holdout_share), min(n, 1))
    return sorted(rng.permutation(n)[:keep].tolist())


def _fit(column: Column, fitted: Sequence[object], config: GenerationConfig) -> _Marginal | Method:
    """The column's fitted distribution, or how it is made when it is not modelled."""
    present = [v for v in fitted if v is not None]
    kinds = {type(v) for v in present}
    if column.supported and present and kinds <= {bytes}:
        return "random"
    if not column.supported or any(isinstance(v, _UNORDERED) for v in present):
        return "not_generated"
    if not present:
        return "marginal"
    null_rate = 1 - len(present) / len(fitted) if column.nullable else 0.0
    if kinds == {bool}:
        share = sum(bool(v) for v in present) / len(present)
        return _Marginal(
            "marginal", null_rate, lambda v: float(bool(v)), lambda u: (u >= 1 - share).tolist()
        )
    if kinds <= {int, float, Decimal}:
        ordered = _ordered([_float(v) for v in present])
        if kinds <= {int}:
            return _Marginal(
                "marginal", null_rate, _float, lambda u: [round(x) for x in _at(ordered, u)]
            )
        exponents = [v.as_tuple().exponent for v in present if isinstance(v, Decimal)]
        digits = max((-e for e in exponents if isinstance(e, int)), default=None)
        return _Marginal(
            "marginal",
            null_rate,
            _float,
            lambda u: [
                float(round(x, digits) if digits is not None else x) for x in _at(ordered, u)
            ],
        )
    codec = _temporal_codec(kinds, present)
    if codec is not None:
        encode, decode = codec
        ordered = _ordered([encode(v) for v in present])
        return _Marginal(
            "marginal", null_rate, encode, lambda u: [decode(x) for x in _at(ordered, u)]
        )
    if kinds <= {UUID}:
        return "random"
    return _categorical([str(v) for v in present], null_rate, config) or "random"


def _categorical(
    labels: Sequence[str], null_rate: float, config: GenerationConfig
) -> _Marginal | None:
    """Categorical when there are few distinct labels; labels seen in fewer than
    `rare_label_min_rows` rows are dropped."""
    counts = Counter(labels)
    if len(counts) > config.categorical_max_distinct:
        return None
    kept = sorted((label, c) for label, c in counts.items() if c >= config.rare_label_min_rows)
    if not kept:
        return None
    names = [label for label, _ in kept]
    weights = np.asarray([c for _, c in kept], dtype=float)
    upper = np.cumsum(weights) / weights.sum()
    rank = {label: float(i) for i, label in enumerate(sorted(counts))}
    last = len(names) - 1

    def invert(u: np.ndarray) -> list[object]:
        chosen = np.minimum(np.searchsorted(upper, u, side="right"), last)
        return [names[i] for i in chosen.tolist()]

    return _Marginal("categorical", null_rate, lambda v: rank[str(v)], invert)


def _reason(column: Column) -> str:
    """Why a `not_generated` column is null. Names a type, never a value."""
    if not column.supported:
        return f"no generator for type {column.data_type}"
    return "values mix types, or have a type with no generator"


def _unmodelled(
    method: Method,
    column: Column,
    fitted: Sequence[object],
    n: int,
    min_rows: int,
    rng: np.random.Generator,
) -> tuple[list[object], TextClass | None]:
    """Random UUIDs, random bytes in the source's length range, or built-in text of the
    column's Text class, so no source value is copied; null for anything else not modelled."""
    present = [v for v in fitted if v is not None]
    if method != "random":
        return [None] * n, None
    null_rate = 1 - len(present) / len(fitted) if column.nullable else 0.0
    nulls = (rng.random(n) < null_rate).tolist()
    text = None
    if all(isinstance(v, UUID) for v in present):
        drawn: Sequence[object] = [UUID(bytes=rng.bytes(16), version=4) for _ in range(n)]
    elif all(isinstance(v, bytes) for v in present):
        lengths = [len(v) for v in present if isinstance(v, bytes)]
        drawn = [rng.bytes(s) for s in rng.integers(min(lengths), max(lengths) + 1, n).tolist()]
    else:
        labels = [str(v) for v in present]
        text = classify(labels)
        drawn = generate_text(text, labels, n, min_rows, rng)
    return [None if null else v for null, v in zip(nulls, drawn, strict=True)], text


def fully_distinct(values: Sequence[object], min_rows: int = 0) -> bool:
    """Whether the non-null values all differ, over at least `min_rows` of them."""
    present = [v for v in values if v is not None]
    return len(present) >= min_rows and len(set(present)) == len(present)


def unique_rule(method: Method, fitted: Sequence[object]) -> bool:
    """Whether a modelled column is generated as unique (ticket 101, issue 53): a number, date,
    time or boolean column whose non-null fitted values all differ, over at least
    `UNIQUE_MIN_ROWS` of them. Label columns are left out: unique, they would copy each
    fitted label once."""
    return method == "marginal" and fully_distinct(fitted, UNIQUE_MIN_ROWS)


def date_orders(
    table: str,
    columns: Mapping[str, Sequence[str]],
    source: Mapping[str, SourceTable],
    fitted: Mapping[str, Sequence[int]],
    relationships: Sequence[Relationship],
) -> list[Ordering]:
    """Pairs of date or datetime columns of one kind, the first never after the second in any
    fitted row where both have a value, over at least `ORDER_MIN_ROWS` of them (issue 62): two
    of the table's `columns`, or a parent's and the table's across a Relationship to another
    table. A pair equal in every such row is ordered as the columns are. A row counts across a
    Relationship only when its parent row is fitted too, so held-out rows never count."""
    real = source[table].columns
    fit = list(fitted[table])
    own = {c: d for c in columns.get(table, ()) if (d := _dates(real[c])) is not None}
    found: list[Ordering] = []
    names = list(own)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            (kind_a, x), (kind_b, y) = own[a], own[b]
            if kind_a is not kind_b:
                continue
            if _before(x[fit], y[fit]):
                found.append((None, a, b))
            elif _before(y[fit], x[fit]):
                found.append((None, b, a))
    for r in relationships:
        if r.child != table or r.parent == table or not own:
            continue
        parent = source[r.parent].columns
        starts = {c: d for c in columns.get(r.parent, ()) if (d := _dates(parent[c])) is not None}
        if not {kind for kind, _ in starts.values()} & {kind for kind, _ in own.values()}:
            continue
        rows = parent_rows(r, parent, real)
        rows[~np.isin(rows, fitted[r.parent])] = -1
        for p, (kind_p, x) in starts.items():
            at = np.append(x, np.nan)[rows][fit]
            found.extend(
                (r, p, c)
                for c, (kind_c, y) in own.items()
                if kind_c is kind_p and _before(at, y[fit])
            )
    return found


def latest_start(
    starts: Sequence[Start],
    tables: Mapping[str, Mapping[str, Sequence[object]]],
    table: str,
    joins: Mapping[Relationship, np.ndarray],
) -> np.ndarray:
    """Per row of `table`, the latest of the starts' values as a number, NaN where none has
    one; a parent's column is read at the parent row `joins` gives (issue 62)."""
    found = [
        _numbers(tables[table][c])
        if r is None
        else np.append(_numbers(tables[r.parent][c]), np.nan)[joins[r]]
        for r, c in starts
    ]
    return reduce(np.fmax, found)


def _order_links(
    tables: Sequence[Table],
    values: Mapping[str, dict[str, list[object]]],
    methods: Mapping[str, Mapping[str, Method]],
    source: Mapping[str, SourceTable],
    fitted: Mapping[str, Sequence[int]],
    relationships: Sequence[Relationship],
    seed: int,
) -> None:
    """Deal each child table's rows out again over its foreign keys, in place, so that its dates
    follow its parents' as they do in the source (ADR 0022). Key and foreign key columns stay
    where they are and every other column of a row moves together: each column, each pair of
    columns of one table and the children per parent keep exactly the values they had."""
    dated = {
        name: [c for c, m in found.items() if m == "marginal" and c in source[name].columns]
        for name, found in methods.items()
    }
    waiting = {
        t.name: orders
        for t in tables
        if (
            orders := [
                (r, first, then)
                for r, first, then in date_orders(t.name, dated, source, fitted, relationships)
                if r is not None
            ]
        )
    }
    real = {name: found.columns for name, found in source.items()}
    while waiting:
        # Parents first, since a parent's own dates may still move. In a loop of tables, one goes
        # first without the links to those that wait.
        name = next(
            (
                t
                for t, orders in waiting.items()
                if not {r.parent for r, _, _ in orders} & {*waiting}
            ),
            next(iter(waiting)),
        )
        orders = [order for order in waiting.pop(name) if order[0].parent not in waiting]
        if not orders:
            continue
        links = dict.fromkeys(r for r, _, _ in orders)
        joins = {r: parent_rows(r, real[r.parent], real[name]) for r in links}
        for r, rows in joins.items():
            rows[~np.isin(rows, fitted[r.parent])] = -1  # held-out rows never count
        starts, ends = _order_dates(orders, real, name, joins)
        fit = list(fitted[name])
        start, end = reduce(np.fmax, starts.values())[fit], reduce(np.fmin, ends.values())[fit]
        both = ~np.isnan(start) & ~np.isnan(end)
        follow = _rank_correlation(start[both], end[both])
        joins = {r: parent_rows(r, values[r.parent], values[name]) for r in links}
        starts, ends = _order_dates(orders, values, name, joins)
        if not any((starts[r, first] > ends[then]).any() for r, first, then in orders):
            continue  # already in order: leave the rows where they were drawn
        index = next(i for i, t in enumerate(tables) if t.name == name)
        # shortcut: one bound per side, so with several pairs a row may be held to an order its
        # source does not have; match each pair by itself if the rows left over matter.
        start, end = reduce(np.fmax, starts.values()), reduce(np.fmin, ends.values())
        row_at = _deal(start, end, follow, _streams(seed, index)(_DEAL))
        for column, method in methods[name].items():
            if method not in ("key", "foreign_key"):
                drawn = values[name][column]
                values[name][column] = [drawn[i] for i in row_at]


def _order_dates(
    orders: Sequence[tuple[Relationship, str, str]],
    tables: Mapping[str, Mapping[str, Sequence[object]]],
    table: str,
    joins: Mapping[Relationship, np.ndarray],
) -> tuple[dict[tuple[Relationship, str], np.ndarray], dict[str, np.ndarray]]:
    """Per row of `table`, each parent date the orders name and each of its own, in seconds
    whether dates or datetimes; NaN where there is none."""

    def seconds(values: Sequence[object]) -> np.ndarray:
        numbers = _numbers(values)
        return (numbers - _UNIX_DAY) * 86400 if date_kind(values) is date else numbers

    starts = {
        (r, c): np.append(seconds(tables[r.parent][c]), np.nan)[joins[r]]
        for r, c in dict.fromkeys((r, first) for r, first, _ in orders)
    }
    return starts, {c: seconds(tables[table][c]) for c in dict.fromkeys(o[2] for o in orders)}


def _rank_correlation(x: np.ndarray, y: np.ndarray) -> float:
    """The correlation of two samples' normal scores, 0 where it is negative or undefined."""
    if len(x) <= 2 or not np.ptp(x) or not np.ptp(y):
        return 0.0
    return max(0.0, float(np.corrcoef(_scores(x), _scores(y))[0, 1]))


def _scores(numbers: np.ndarray) -> np.ndarray:
    ranks = np.asarray(rankdata(numbers), dtype=float)
    return np.asarray(ndtri(ranks / (len(numbers) + 1)), dtype=float)


def _deal(
    start: np.ndarray, end: np.ndarray, follow: float, rng: np.random.Generator
) -> np.ndarray:
    """For each place with its `start`, the row that goes there: as many rows as possible at a
    place that starts no later than the row's `end`. Rows go in order of `end`, so a place open to
    one is open to every later one and no choice costs a match; `follow`, from 0 to 1, is how far
    the places they take rise with it. Rows that fit nowhere fill the places left, at random."""
    n = len(start)
    opens, closes = np.nan_to_num(start, nan=-np.inf), np.nan_to_num(end, nan=np.inf)
    places, rows = (np.lexsort((rng.random(n), x)) for x in (opens, closes))
    noise = rng.standard_normal(n)
    score = follow * _scores(opens) + math.sqrt(1 - follow**2) * noise
    queue = list(zip(score[places].tolist(), places.tolist(), strict=True))
    # How many places are open by each row's end.
    ready = np.searchsorted(opens[places], closes[rows], side="right").tolist()
    row_at = np.full(n, -1, dtype=np.int64)
    waiting: list[tuple[float, int]] = []
    left: list[int] = []
    at = 0
    for row, until in zip(rows.tolist(), ready, strict=True):
        while at < until:
            heapq.heappush(waiting, queue[at])
            at += 1
        if waiting:
            row_at[heapq.heappop(waiting)[1]] = row
        else:
            left.append(row)
    row_at[row_at < 0] = rng.permutation(np.asarray(left, dtype=np.int64))
    return row_at


def date_kind(values: Sequence[object]) -> type | None:
    """`date` or `datetime` by the first non-null value; None for any other column."""
    kind = type(next((v for v in values if v is not None), None))
    return kind if kind in (date, datetime) else None


def epoch_days(numbers: np.ndarray, kind: type) -> np.ndarray:
    """Dates or datetimes as numbers, as days since 1970-01-01 (UTC days for datetimes);
    NaN stays NaN."""
    return numbers - _UNIX_DAY if kind is date else np.floor(numbers / 86400)


def weekdays(numbers: np.ndarray, kind: type) -> np.ndarray:
    """Weekdays of dates or datetimes as numbers, Monday 0; NaN stays NaN."""
    return (epoch_days(numbers, kind) + 3) % 7  # 1970-01-01 was a Thursday


def _dates(values: Sequence[object]) -> tuple[type, np.ndarray] | None:
    """A date or datetime column's kind and its values as numbers, NaN for null; None for any
    other column."""
    kind = date_kind(values)
    numbers = as_numbers(values) if kind else None
    return None if kind is None or numbers is None else (kind, numbers)


def _before(x: np.ndarray, y: np.ndarray) -> bool:
    both = ~np.isnan(x) & ~np.isnan(y)
    return int(both.sum()) >= ORDER_MIN_ROWS and bool((x[both] <= y[both]).all())


def _numbers(values: Sequence[object]) -> np.ndarray:
    numbers = as_numbers(values)
    return np.full(len(values), np.nan) if numbers is None else numbers


def _without_repeats(
    drawn: list[object], marginal: _Marginal, rng: np.random.Generator
) -> list[object]:
    """A unique column as a sample without replacement from its marginal (issue 53). A row
    keeps its draw unless an earlier row holds the value; each repeat is drawn again from the
    marginal, skipping values already used. Once a round as large as the column finds no
    unused value, the marginal is read at evenly spaced quantiles, and the repeats left take
    the unused values found there, weighted by how often each is read. When there are too
    few, the rows left keep their repeats."""
    rows = len(drawn)
    used: set[object] = set()
    repeats = []
    for row, value in enumerate(drawn):
        if value is None:
            continue
        if value in used:
            repeats.append(row)
        used.add(value)
    spent = 0
    while repeats and spent < _REDRAWS * rows:
        size = min(rows, max(64, 2 * len(repeats), spent))  # rounds grow, at most a column
        spent += size
        left = len(repeats)
        for value in marginal.invert(rng.random(size)):
            if value not in used:
                used.add(value)
                drawn[repeats.pop()] = value
                if not repeats:
                    break
        if len(repeats) == left and size == rows:
            break  # few unused values are left, if any
    if repeats:
        spare: Counter[object] = Counter()
        for start in range(0, _SWEEP * rows, rows):
            quantiles = (np.arange(start, start + rows) + 0.5) / (_SWEEP * rows)
            spare.update(v for v in marginal.invert(quantiles) if v not in used)
        found = list(spare)
        if found:
            weights = np.asarray([spare[v] for v in found], dtype=float)
            take = min(len(repeats), len(found))
            for i in rng.choice(len(found), take, replace=False, p=weights / weights.sum()):
                drawn[repeats.pop()] = found[int(i)]
    return drawn


def _gaps(
    table: str,
    modelled: Mapping[str, tuple[_Marginal, list[object], int]],
    source: Mapping[str, SourceTable],
    fit: Sequence[int],
    min_rows: int,
) -> dict[str, _Gap]:
    """The table's date columns kept after starts in the same table (issue 62), each after its
    own starts. Orders can form a cycle only through nulls; a column in one waits for no start
    that is not drawn yet. A child's dates are not kept after its parent's: the parent's date is
    not in the child's copula, so the gap would be drawn blind to it. A column is kept after its
    starts only when at least `min_rows` fitted rows have a gap, and a weekday's own gaps are
    read only when at least `min_rows` fitted rows start on it."""
    names = [c for c, (m, _, _) in modelled.items() if m.method == "marginal"]
    orders = date_orders(table, {table: names}, source, {table: fit}, ())
    ends = list(dict.fromkeys(then for _, _, then in orders))
    done = set(modelled) - set(ends)
    real = {table: source[table].columns}
    gaps: dict[str, _Gap] = {}
    while ends:
        name = next((c for c in ends if all(f in done for _, f, t in orders if t == c)), ends[0])
        ends.remove(name)
        starts = tuple((r, f) for r, f, t in orders if t == name and f in done)
        done.add(name)
        if not starts:
            continue
        _, values, _ = modelled[name]
        latest = latest_start(starts, real, table, {})[fit]
        # Never negative: every start is never after the column in a fitted row.
        offsets = _numbers(real[table][name])[fit] - latest
        pool = np.sort(offsets[~np.isnan(offsets)])
        if len(pool) < min_rows:  # too few gaps to read without copying one: measured only
            continue
        kind = date_kind(values) or date
        weekday = np.where(np.isnan(offsets), np.nan, weekdays(latest, kind))
        by_weekday = {day: np.sort(offsets[weekday == day]) for day in range(7)}
        gaps[name] = _Gap(
            starts=starts,
            gaps=pool,
            decode=number_decoder(values),
            kind=kind,
            by_weekday={day: o for day, o in by_weekday.items() if len(o) >= min_rows},
        )
    return gaps


def _repaired(
    drawn: list[object],
    gap: _Gap,
    latest: np.ndarray,
    unique: bool,
    rng: np.random.Generator,
) -> list[object]:
    """The column's own draw, except in rows where it falls before the latest of its starts
    (issue 62): there it becomes that start plus a gap read at a fresh position. When another
    row's own draw is that value, or is null, and that row's start is not after the moved
    row's draw, the two rows swap their draws instead, so the column keeps the values it drew
    and their weekday and month shares. A unique column draws a moved row's gap again while
    its value repeats, at most `_REDRAWS` times; the order holds either way."""
    numbers = _numbers(drawn)
    rows = np.flatnonzero(numbers < latest)  # NaN, a null on either side, compares false
    at = latest[rows] + gap.offsets(rng.random(rows.size), latest[rows])
    wanted = [gap.decode(float(t)) for t in at]
    targets = _numbers(wanted)
    starts = np.where(np.isnan(latest), -np.inf, latest)
    partners = _partners(numbers, starts, rows, targets)
    out = list(drawn)
    used = set(out) if unique else set()
    for i, row in enumerate(rows.tolist()):
        lists = (partners.get(float(targets[i])), partners.get(None))
        other = next((p.pop() for p in lists if p and starts[p[-1]] <= numbers[row]), None)
        if other is not None:
            out[row], out[other] = out[other], out[row]
            continue
        used.discard(out[row])
        value = wanted[i]
        for _ in range(_REDRAWS if unique else 0):
            if value not in used:
                break
            value = gap.decode(float(latest[row] + gap.offsets(rng.random(1), latest[[row]])[0]))
        out[row] = value
        used.add(value)
    return out


def _partners(
    numbers: np.ndarray, starts: np.ndarray, moved: np.ndarray, targets: np.ndarray
) -> dict[float | None, list[int]]:
    """The rows that keep their draw and could swap it with a moved row's (issue 62): those
    whose draw is null (key None) or a moved row's target, by draw, the earliest start last."""
    if not moved.size:  # nothing to swap: skip the pass over every null row
        return {}
    keep = np.ones(len(numbers), dtype=bool)
    keep[moved] = False
    keep &= np.isnan(numbers) | np.isin(numbers, targets)
    rows = np.flatnonzero(keep)
    found: dict[float | None, list[int]] = {}
    for row in rows[np.argsort(-starts[rows], kind="stable")].tolist():
        value = float(numbers[row])
        found.setdefault(None if math.isnan(value) else value, []).append(row)
    return found


def _uniforms(
    modelled: Mapping[str, tuple[_Marginal, list[object], int]],
    n: int,
    fitted_rows: int,
    config: GenerationConfig,
    stream: Callable[..., np.random.Generator],
) -> dict[str, np.ndarray]:
    """Each modelled column's uniform positions: jointly from the Gaussian copula, or
    independently for the baseline (and wherever a correlation cannot be estimated)."""
    if config.generator == "independent_marginals" or len(modelled) < 2 or fitted_rows < 2:
        return {name: stream(_COLUMN, p).random(n) for name, (_, _, p) in modelled.items()}
    scores = np.column_stack([_normal_scores(m, fitted) for m, fitted, _ in modelled.values()])
    root = _correlation_root(scores)
    u = np.asarray(ndtr(stream(_COPULA).standard_normal((n, len(modelled))) @ root.T), dtype=float)
    return {name: u[:, i] for i, name in enumerate(modelled)}


def _normal_scores(marginal: _Marginal, fitted: Sequence[object]) -> np.ndarray:
    """Normal scores of the column's average ranks, nulls lowest."""
    order = np.asarray([-np.inf if v is None else marginal.score(v) for v in fitted])
    ranks = np.asarray(rankdata(order), dtype=float)
    return np.asarray(ndtri(ranks / (len(order) + 1)), dtype=float)


def _correlation_root(scores: np.ndarray) -> np.ndarray:
    """A matrix R with R @ R.T the scores' correlation, made positive definite. A constant
    column has no correlation and stays independent."""
    with np.errstate(invalid="ignore", divide="ignore"):
        correlation = np.nan_to_num(np.atleast_2d(np.corrcoef(scores, rowvar=False)), nan=0.0)
    return correlation_root(correlation)


def correlation_root(correlation: np.ndarray) -> np.ndarray:
    """A matrix R with R @ R.T the correlation, made positive definite."""
    np.fill_diagonal(correlation, 1.0)
    eigenvalues, vectors = np.linalg.eigh(correlation)
    root = vectors * np.sqrt(np.clip(eigenvalues, 1e-9, None))
    return root / np.sqrt((root**2).sum(axis=1))[:, None]


def as_numbers(values: Sequence[object]) -> np.ndarray | None:
    """Numbers, dates or times as floats in their order, NaN for null; None for anything
    else, booleans included."""
    present = [v for v in values if v is not None]
    kinds = {type(v) for v in present}
    if kinds <= {int, float, Decimal}:
        encode: Callable[[object], float] = _float
    else:
        codec = _temporal_codec(kinds, present)
        if codec is None:
            return None
        encode = codec[0]
    return np.asarray([np.nan if v is None else encode(v) for v in values], dtype=float)


def number_decoder(values: Sequence[object]) -> Callable[[float], object]:
    """The inverse of `as_numbers` for these values: a float back to a number, date or time."""
    present = [v for v in values if v is not None]
    codec = _temporal_codec({type(v) for v in present}, present)
    return codec[1] if codec else float


def _float(v: object) -> float:
    assert isinstance(v, int | float | Decimal)
    return float(v)


def _ordered(numbers: Sequence[float]) -> np.ndarray:
    return np.sort(np.asarray(numbers, dtype=float))


def _at(ordered: np.ndarray, u: np.ndarray) -> list[float]:
    """The empirical distribution at uniform positions, interpolating between neighbours."""
    if len(ordered) == 1:
        return [float(ordered[0])] * len(u)
    return [float(v) for v in np.interp(u * (len(ordered) - 1), np.arange(len(ordered)), ordered)]


def _temporal_codec(
    kinds: set[type], present: Sequence[object]
) -> tuple[Callable[[object], float], Callable[[float], object]] | None:
    # A start plus a gap can pass the last date there is, where an open end is written as
    # 9999-01-01 (issue 214): it then reads as that last date.
    if kinds <= {date}:
        days: dict[int, date] = {}  # one object per day, so a large column stays small (issue 65)

        def day(x: float) -> object:
            ordinal = min(round(x), date.max.toordinal())
            if ordinal not in days:
                days[ordinal] = date.fromordinal(ordinal)
            return days[ordinal]

        return lambda v: float(v.toordinal()), day
    if kinds <= {datetime}:
        aware = all(v.tzinfo is not None for v in present)  # type: ignore[attr-defined]

        def encode(v: object) -> float:
            assert isinstance(v, datetime)
            naive = v.astimezone(UTC).replace(tzinfo=None) if v.tzinfo else v
            return (naive - _EPOCH).total_seconds()

        def decode(x: float) -> object:
            since = timedelta(microseconds=round(x * 1_000_000))
            moment = _EPOCH + min(since, datetime.max - _EPOCH)
            return moment.replace(tzinfo=UTC) if aware else moment

        return encode, decode
    if kinds <= {time}:
        return (
            lambda v: float(v.hour * 3600 + v.minute * 60 + v.second),
            lambda x: (datetime.min + timedelta(seconds=round(x))).time(),
        )
    if kinds <= {timedelta}:
        return (
            lambda v: v.total_seconds(),
            lambda x: timedelta(seconds=x),
        )
    return None
