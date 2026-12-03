"""Relational generation: a Gaussian copula per table, or independent marginals as the baseline
(tickets 101 and 104, ADR 0007).

Every table keeps its source row count. Key columns get fresh surrogate values. A foreign key
copies the referenced values of a generated parent row: the driving Relationship of each table
hands out the source's children-per-parent counts, shuffled over the generated parents; other
foreign keys pick parents uniformly. Every other modelled column has its own empirical
distribution, fitted on the rows that are not held out, and is read at a uniform position. The
copula draws those positions jointly, with the correlation of the columns' normal scores, and
conditional on the normal scores drawn for each row's driving parent (issue 55), so a child's
columns follow its parent's as they do in the source; the baseline draws them independently.
All randomness comes from numpy PCG64 streams seeded by (seed, table, purpose), so the output
depends only on the inputs.
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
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
    TableSummary,
)

# Purposes of the random streams, one per (seed, table, purpose, column).
_SPLIT, _DRIVE, _KEYS, _LINKS, _COLUMN, _COPULA = range(6)
_EPOCH = datetime(1970, 1, 1)
_UNORDERED = (bytes, bytearray, memoryview, list, dict, tuple)
# Parent directions weaker than this share of the strongest are not regressed on, so nearly
# collinear parent columns cannot amplify the small gaps between their drawn scores.
_PARENT_RTOL = 1e-3
# Fitted rows needed per parent column conditioned on: fewer rows overfit the regression, and
# children then copy source rows.
_ROWS_PER_PARENT_COLUMN = 10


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
class _Latent:
    """A generated table's copula coordinates, kept for the children drawn conditional on it."""

    fit: Mapping[int, int]  # source row -> its position among the fitted rows
    scores: np.ndarray  # fitted rows x modelled columns: the source's normal scores
    drawn: np.ndarray  # generated rows x modelled columns: the normal scores drawn


def generate(
    blueprint: Blueprint, source: Mapping[str, SourceTable], config: GenerationConfig
) -> Generated:
    tables = sorted(blueprint.tables, key=lambda t: t.name)
    rows = {t.name: source[t.name].rows for t in tables}
    relationships = usable_relationships(blueprint)
    keys = usable_keys(blueprint, relationships)
    values: dict[str, dict[str, list[object]]] = {t.name: {} for t in tables}
    methods: dict[str, dict[str, Method]] = {t.name: {} for t in tables}
    links: list[tuple[Relationship, np.ndarray]] = []
    fit_rows: dict[str, tuple[int, ...]] = {}

    for index, table in enumerate(tables):
        plan = _plan(table, keys, relationships)
        stream = _streams(config.seed, index)
        drive = _drive(plan.driving, source, stream(_DRIVE)) if plan.driving else None
        if plan.driving and drive is not None:  # both or neither; the check narrows the type
            links.append((plan.driving, drive))
        _fill_keys(table, plan, source[table.name], rows[table.name], drive, stream(_KEYS), values)
        links.extend(_link_others(plan, source, rows, table.name, drive, stream(_LINKS)))
        for name in values[table.name]:
            methods[table.name][name] = "key"

    _copy_links(links, values, methods)

    index_of = {t.name: i for i, t in enumerate(tables)}
    parents: dict[str, list[tuple[Relationship, np.ndarray]]] = {}
    for link in links:
        parents.setdefault(link[0].child, []).append(link)
    latent: dict[str, _Latent] = {}
    for table in _parents_first(tables, parents):
        stream = _streams(config.seed, index_of[table.name])
        n = rows[table.name]
        fit = _fit_rows(n, config.holdout_share, stream(_SPLIT))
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
            values[table.name][column.name] = _unmodelled(
                marginal, column, fitted, n, stream(_COLUMN, position)
            )
            methods[table.name][column.name] = marginal
        copula = config.generator == "gaussian_copula" and len(fit) >= 2
        scores = _scores(modelled, len(fit)) if copula else None
        given = _given(parents.get(table.name, []), latent, source, fit) if copula else None
        uniforms = _uniforms(modelled, scores, n, stream, given)
        for name, (marginal, _, _) in modelled.items():
            values[table.name][name] = marginal.sample(uniforms[name])
            methods[table.name][name] = marginal.method
        if scores is not None:
            latent[table.name] = _Latent(
                fit={row: i for i, row in enumerate(fit)},
                scores=scores,
                drawn=np.column_stack(
                    [ndtri(np.clip(uniforms[name], 1e-12, 1 - 1e-12)) for name in modelled]
                )
                if modelled
                else np.empty((n, 0)),
            )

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
            )
            for t in tables
        ),
        keys=keys,
        relationships=relationships,
        fitted={t.name: fit_rows[t.name] for t in tables},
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


def _plan(table: Table, keys: Sequence[Key], relationships: Sequence[Relationship]) -> _Plan:
    own_keys = tuple(k for k in keys if k.table == table.name)
    primary = next((k for k in own_keys if k.primary), own_keys[0] if own_keys else None)
    key_columns = set(primary.columns) if primary else set()
    outgoing = [r for r in relationships if r.child == table.name]
    in_key = [r for r in outgoing if set(r.child_columns) <= key_columns]
    driving = in_key[0] if in_key else (outgoing[0] if outgoing else None)
    others: list[Relationship] = []
    covered = set(driving.child_columns) if driving else set()
    # Widest first; a Relationship over columns already filled is implied or conflicting, and
    # the integrity check reports it either way.
    for r in sorted(
        (r for r in outgoing if r != driving),
        key=lambda r: (-len(r.child_columns), r.child_columns),
    ):
        if covered.isdisjoint(r.child_columns):
            others.append(r)
            covered |= set(r.child_columns)
    return _Plan(
        primary=primary,
        keys=own_keys,
        driving=driving,
        others=tuple(others),
        grouped=bool(in_key),
    )


def _streams(seed: int, table: int) -> Callable[..., np.random.Generator]:
    def stream(purpose: int, extra: int = 0) -> np.random.Generator:
        return np.random.default_rng([seed, table, purpose, extra])

    return stream


def _tuples(
    columns: Mapping[str, Sequence[object]], names: Sequence[str]
) -> list[tuple[object, ...]]:
    return list(zip(*(columns[n] for n in names), strict=True))


def parent_rows(
    relationship: Relationship,
    parent: Mapping[str, Sequence[object]],
    child: Mapping[str, Sequence[object]],
) -> np.ndarray:
    """The parent row each child row references: -1 where its foreign key is null or matches
    no parent, the first match where parent values repeat."""
    first: dict[tuple[object, ...], int] = {}
    for i, values in enumerate(_tuples(parent, relationship.parent_columns)):
        first.setdefault(values, i)
    return np.asarray(
        [
            -1 if None in values else first.get(values, -1)
            for values in _tuples(child, relationship.child_columns)
        ],
        dtype=np.int64,
    )


def _drive(
    relationship: Relationship,
    source: Mapping[str, SourceTable],
    rng: np.random.Generator,
) -> np.ndarray:
    """A parent row per child row (-1 for null): the source's children-per-parent counts,
    shuffled over the generated parents. Children whose parent is missing in the source go to
    random parents; grouped rows stay contiguous."""
    child = _tuples(source[relationship.child].columns, relationship.child_columns)
    parents = _tuples(source[relationship.parent].columns, relationship.parent_columns)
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
    return np.concatenate(
        [np.repeat(np.arange(len(shuffled)), shuffled), np.full(nulls, -1, dtype=np.int64)]
    )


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
    table: str,
    drive: np.ndarray | None,
    rng: np.random.Generator,
) -> list[tuple[Relationship, np.ndarray]]:
    """Parents for the non-driving foreign keys. Those inside a grouped primary Key with no
    column of its own are drawn without replacement per group, so the Key stays unique."""
    n = rows[table]
    key_columns = set(plan.primary.columns) if plan.primary else set()
    joint = [r for r in plan.others if set(r.child_columns) <= key_columns] if plan.grouped else []
    if key_columns - plan.linked:
        joint = []
    links: list[tuple[Relationship, np.ndarray]] = []
    if joint and drive is not None:
        links.extend(zip(joint, _joint_parents(joint, rows, drive, rng), strict=True))
    for relationship in plan.others:
        if relationship in joint:
            continue
        child = _tuples(source[table].columns, relationship.child_columns)
        null_rate = sum(None in t for t in child) / len(child) if child else 0.0
        size = rows[relationship.parent]
        picks = rng.integers(0, size, n) if size else np.full(n, -1, dtype=np.int64)
        picks[rng.random(n) < null_rate] = -1
        links.append((relationship, picks))
    return links


def _joint_parents(
    joint: Sequence[Relationship],
    rows: Mapping[str, int],
    drive: np.ndarray,
    rng: np.random.Generator,
) -> list[np.ndarray]:
    sizes = [rows[r.parent] for r in joint]
    space = int(np.prod(sizes, dtype=object))
    out = [np.full(len(drive), -1, dtype=np.int64) for _ in joint]
    if space == 0:
        return out
    starts = np.flatnonzero(np.r_[True, drive[1:] != drive[:-1]]).tolist() if len(drive) else []
    for start, end in zip(starts, [*starts[1:], len(drive)], strict=True):
        k = int(end - start)
        if space < 2**62:
            take = min(k, space)
            picks = rng.choice(space, size=take, replace=False)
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


def _parents_first(
    tables: Sequence[Table], parents: Mapping[str, Sequence[tuple[Relationship, np.ndarray]]]
) -> list[Table]:
    """Each table after its parents, so its rows can be drawn conditional on theirs; a cycle
    is cut where it closes, and that parent is left out of the condition."""
    by_name = {t.name: t for t in tables}
    order: dict[str, Table] = {}

    def visit(name: str, path: frozenset[str]) -> None:
        if name in order or name in path:
            return
        for relationship, _ in parents.get(name, ()):
            visit(relationship.parent, path | {name})
        order[name] = by_name[name]

    for table in tables:
        visit(table.name, frozenset())
    return list(order.values())


def _given(
    links: Sequence[tuple[Relationship, np.ndarray]],
    latent: Mapping[str, _Latent],
    source: Mapping[str, SourceTable],
    fit: Sequence[int],
) -> tuple[np.ndarray, np.ndarray] | None:
    """The drawn parents' normal scores beside each fitted source row and each generated row,
    side by side, NaN where a row has no such parent (or its source parent is held out). A
    parent not drawn yet, or with too few fitted rows for its columns and those before it, is
    left out; None if all are."""
    seen: list[np.ndarray] = []
    drawn: list[np.ndarray] = []
    for relationship, picks in links:
        parent = latent.get(relationship.parent)
        if parent is None or not parent.scores.shape[1]:
            continue
        rows = parent_rows(
            relationship, source[relationship.parent].columns, source[relationship.child].columns
        )
        at = np.asarray([parent.fit.get(int(rows[i]), -1) for i in fit], dtype=np.int64)
        width = sum(s.shape[1] for s in seen) + parent.scores.shape[1]
        if (at >= 0).sum() < _ROWS_PER_PARENT_COLUMN * width:
            continue
        blank = np.full((1, parent.scores.shape[1]), np.nan)  # position -1 picks it
        seen.append(np.vstack([parent.scores, blank])[at])
        drawn.append(np.vstack([parent.drawn, blank])[picks])
    return (np.hstack(seen), np.hstack(drawn)) if seen else None


def _fit_rows(n: int, holdout_share: float, rng: np.random.Generator) -> list[int]:
    """Row positions the generators are fitted on; the rest is the privacy holdout."""
    keep = max(n - int(n * holdout_share), min(n, 1))
    return sorted(rng.permutation(n)[:keep].tolist())


def _fit(column: Column, fitted: Sequence[object], config: GenerationConfig) -> _Marginal | Method:
    """The column's fitted distribution, or how it is made when it is not modelled."""
    present = [v for v in fitted if v is not None]
    if not column.supported or any(isinstance(v, _UNORDERED) for v in present):
        return "not_generated"
    if not present:
        return "marginal"
    null_rate = 1 - len(present) / len(fitted) if column.nullable else 0.0
    kinds = {type(v) for v in present}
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


def _unmodelled(
    method: Method, column: Column, fitted: Sequence[object], n: int, rng: np.random.Generator
) -> list[object]:
    """Random UUIDs or random letters in the source's length range, so no source text is
    copied; null for anything else that is not modelled."""
    present = [v for v in fitted if v is not None]
    if method != "random":
        return [None] * n
    null_rate = 1 - len(present) / len(fitted) if column.nullable else 0.0
    nulls = (rng.random(n) < null_rate).tolist()
    if all(isinstance(v, UUID) for v in present):
        drawn: list[object] = [UUID(bytes=rng.bytes(16), version=4) for _ in range(n)]
    else:
        drawn = _random_text([len(str(v)) for v in present], n, rng)
    return [None if null else v for null, v in zip(nulls, drawn, strict=True)]


def _uniforms(
    modelled: Mapping[str, tuple[_Marginal, list[object], int]],
    scores: np.ndarray | None,
    n: int,
    stream: Callable[..., np.random.Generator],
    given: tuple[np.ndarray, np.ndarray] | None,
) -> dict[str, np.ndarray]:
    """Each modelled column's uniform positions: jointly from the Gaussian copula, given the
    driving parent's scores when there are some, or independently for the baseline (and
    wherever a correlation cannot be estimated)."""
    if scores is None or len(modelled) < (1 if given else 2):
        return {name: stream(_COLUMN, p).random(n) for name, (_, _, p) in modelled.items()}
    if given:
        z = _conditioned(scores, *given, stream(_COPULA))
    else:
        root = _correlation_root(_correlation(scores))
        z = stream(_COPULA).standard_normal((n, len(modelled))) @ root.T
    u = np.asarray(ndtr(z), dtype=float)
    return {name: u[:, i] for i, name in enumerate(modelled)}


def _conditioned(
    scores: np.ndarray, seen: np.ndarray, drawn: np.ndarray, rng: np.random.Generator
) -> np.ndarray:
    """Normal scores drawn conditional on the parents': the child's columns regressed on the
    parents' columns a row has, plus the residual's correlation. A row with no parent is
    drawn from the child's own correlation."""
    k = seen.shape[1]
    joint = _pairwise(np.column_stack([seen, scores]))
    joint[k:, k:] = _correlation(scores)  # the child's own block, as without parents
    sigma = (root := _correlation_root(joint)) @ root.T
    z = rng.standard_normal((len(drawn), scores.shape[1]))
    patterns, which = np.unique(~np.isnan(drawn), axis=0, return_inverse=True)
    for i, pattern in enumerate(patterns):
        rows, cols = which.reshape(-1) == i, np.flatnonzero(pattern)
        inverse = np.linalg.pinv(sigma[np.ix_(cols, cols)], rtol=_PARENT_RTOL, hermitian=True)
        weights = sigma[k:, cols] @ inverse
        residual = _root(sigma[k:, k:] - weights @ sigma[cols, k:])
        z[rows] = drawn[np.ix_(rows, cols)] @ weights.T + z[rows] @ residual.T
    return z


def _pairwise(scores: np.ndarray) -> np.ndarray:
    """Normal scores' correlations over the rows where both columns have one (NaN where not),
    taking their mean as 0, as it is over all rows."""
    present = ~np.isnan(scores)
    x = np.where(present, scores, 0.0)
    squares = (x**2).T @ present.astype(float)  # [i, j]: x_i² summed where j is present too
    with np.errstate(invalid="ignore", divide="ignore"):
        correlation = np.nan_to_num((x.T @ x) / np.sqrt(squares * squares.T), nan=0.0)
    np.fill_diagonal(correlation, 1.0)
    return np.asarray(correlation, dtype=float)


def _scores(modelled: Mapping[str, tuple[_Marginal, list[object], int]], rows: int) -> np.ndarray:
    """Fitted rows x modelled columns: the source's normal scores."""
    if not modelled:
        return np.empty((rows, 0))
    return np.column_stack([_normal_scores(m, fitted) for m, fitted, _ in modelled.values()])


def _normal_scores(marginal: _Marginal, fitted: Sequence[object]) -> np.ndarray:
    """Normal scores of the column's average ranks, nulls lowest."""
    order = np.asarray([-np.inf if v is None else marginal.score(v) for v in fitted])
    ranks = np.asarray(rankdata(order), dtype=float)
    return np.asarray(ndtri(ranks / (len(order) + 1)), dtype=float)


def _correlation(scores: np.ndarray) -> np.ndarray:
    """The scores' correlation. A constant column has none and stays independent."""
    with np.errstate(invalid="ignore", divide="ignore"):
        correlation = np.nan_to_num(np.atleast_2d(np.corrcoef(scores, rowvar=False)), nan=0.0)
    np.fill_diagonal(correlation, 1.0)
    return np.asarray(correlation, dtype=float)


def _correlation_root(correlation: np.ndarray) -> np.ndarray:
    """A matrix R with R @ R.T the correlation, made positive definite."""
    root = _root(correlation)
    return root / np.sqrt((root**2).sum(axis=1))[:, None]


def _root(matrix: np.ndarray) -> np.ndarray:
    """A matrix R with R @ R.T the symmetric matrix, negative eigenvalues clipped."""
    eigenvalues, vectors = np.linalg.eigh(matrix)
    return vectors * np.sqrt(np.clip(eigenvalues, 1e-9, None))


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
    if kinds <= {date}:
        return (
            lambda v: float(v.toordinal()),
            lambda x: date.fromordinal(round(x)),
        )
    if kinds <= {datetime}:
        aware = all(v.tzinfo is not None for v in present)  # type: ignore[attr-defined]

        def encode(v: object) -> float:
            assert isinstance(v, datetime)
            naive = v.astimezone(UTC).replace(tzinfo=None) if v.tzinfo else v
            return (naive - _EPOCH).total_seconds()

        def decode(x: float) -> object:
            moment = _EPOCH + timedelta(microseconds=round(x * 1_000_000))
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


def _random_text(lengths: Sequence[int], n: int, rng: np.random.Generator) -> list[object]:
    sizes = rng.integers(min(lengths), max(lengths) + 1, n)
    letters = "".join(chr(97 + c) for c in rng.integers(0, 26, int(sizes.sum())).tolist())
    ends = np.cumsum(sizes).tolist()
    return [letters[end - size : end] for end, size in zip(ends, sizes.tolist(), strict=True)]
