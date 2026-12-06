"""How close a generated copy is to its source (ticket 103).

Every score is in [0, 1], where 1 is identical, and compares the copy with all source rows.
Only modelled columns are measured: keys, foreign keys and random text and bytes are not. Scores are
aggregates and never carry a value (ADR 0008).
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Literal

import numpy as np
from scipy.stats import rankdata

from data_mirage.domain.generation import (
    Generated,
    as_numbers,
    date_kind,
    date_orders,
    epoch_days,
    fully_distinct,
    key_tuples,
    latest_start,
    parent_rows,
    unique_rule,
    weekdays,
)
from data_mirage.domain.model import (
    ColumnFidelity,
    CrossPairFidelity,
    DateOrder,
    Fidelity,
    GeneratorName,
    PairFidelity,
    Relationship,
    RelationshipFidelity,
    Seasonality,
    SourceTable,
    UniqueColumn,
)

_MEASURED = {"marginal", "categorical"}
_DIGITS = 6
type _Numbers = tuple[np.ndarray, np.ndarray]  # the source's, the copy's
type _Labels = tuple[Sequence[object], Sequence[object]]


def measure(
    generator: GeneratorName,
    source: Mapping[str, SourceTable],
    generated: Generated,
) -> Fidelity:
    tables = {t.name: t.columns for t in generated.tables}
    columns: list[ColumnFidelity] = []
    pairs: list[PairFidelity] = []
    measured: dict[str, tuple[dict[str, _Numbers], dict[str, _Labels]]] = {}
    unique: list[UniqueColumn] = []
    seasons: list[Seasonality] = []
    for summary in generated.summaries:
        real, fake = source[summary.name].columns, tables[summary.name]
        numbers: dict[str, _Numbers] = {}
        labels: dict[str, _Labels] = {}
        measured[summary.name] = (numbers, labels)
        for name, method in summary.columns.items():
            if method not in _MEASURED or name not in real:
                continue
            if unique_rule(method, [real[name][i] for i in generated.fitted[summary.name]]):
                kept = fully_distinct(fake[name])
                unique.append(UniqueColumn(table=summary.name, column=name, kept=kept))
            encoded = (as_numbers(real[name]), as_numbers(fake[name]))
            if method == "marginal" and encoded[0] is not None and encoded[1] is not None:
                numbers[name] = (encoded[0], encoded[1])
            else:
                labels[name] = (real[name], fake[name])
        for name, (a, b) in numbers.items():
            if (score := _ks_complement(a, b)) is not None:
                columns.append(_column(summary.name, name, "ks_complement", score, a, b))
            if (kind := date_kind(real[name])) and (s := _seasonality(kind, a, b)) is not None:
                seasons.append(Seasonality(table=summary.name, column=name, **s))
        for name, (x, y) in labels.items():
            if (score := _tv_complement(x, y)) is not None:
                columns.append(_column(summary.name, name, "tv_complement", score, x, y))
        pairs += _pairs(summary.name, numbers, _correlation_similarity, "correlation_similarity")
        pairs += _pairs(summary.name, labels, _contingency_similarity, "contingency_similarity")
    relationships = [
        RelationshipFidelity(relationship=r.describe(), score=round(score, _DIGITS))
        for r in generated.relationships
        if (score := _children_similarity(r, source, tables, generated.scales)) is not None
    ]
    return Fidelity(
        generator=generator,
        columns=tuple(columns),
        pairs=tuple(pairs),
        relationships=tuple(relationships),
        cross_pairs=tuple(
            p for r in generated.relationships for p in _cross_pairs(r, source, tables, measured)
        ),
        unique_columns=tuple(unique),
        uniqueness_preserved=(
            round(sum(u.kept for u in unique) / len(unique), _DIGITS) if unique else None
        ),
        date_orders=tuple(_date_orders(source, generated, tables)),
        seasonality=tuple(seasons),
    )


def _date_orders(
    source: Mapping[str, SourceTable],
    generated: Generated,
    tables: Mapping[str, Mapping[str, Sequence[object]]],
) -> list[DateOrder]:
    """Each pair of date columns ordered in every fitted source row, and the share of the
    copy's rows that break the order (issue 62)."""
    columns = {
        s.name: [c for c, m in s.columns.items() if m == "marginal" and c in source[s.name].columns]
        for s in generated.summaries
    }
    found = []
    for table in columns:
        orders = date_orders(table, columns, source, generated.fitted, generated.relationships)
        joins = {
            r: parent_rows(r, tables[r.parent], tables[table])
            for r in {r for r, _, _ in orders if r is not None}
        }
        for r, first, then in orders:
            start = latest_start([(r, first)], tables, table, joins)
            end = latest_start([(None, then)], tables, table, joins)  # the column's own values
            both = ~np.isnan(start) & ~np.isnan(end)
            found.append(
                DateOrder(
                    table=table,
                    relationship=r.describe() if r else None,
                    columns=(first, then),
                    violation_rate=(
                        round(float((start[both] > end[both]).mean()), _DIGITS)
                        if both.any()
                        else None
                    ),
                )
            )
    return found


def _seasonality(kind: type, real: np.ndarray, fake: np.ndarray) -> dict[str, float] | None:
    """1 - total variation distance between the shares per weekday and per month (issue 62)."""
    a, b = real[~np.isnan(real)], fake[~np.isnan(fake)]
    if not len(a) or not len(b):
        return None
    day = [weekdays(x, kind).astype(np.int64) for x in (a, b)]
    month = [
        epoch_days(x, kind).astype("datetime64[D]").astype("datetime64[M]").astype(np.int64) % 12
        for x in (a, b)
    ]
    return {
        "weekday_score": round(_share_similarity(day[0], day[1], 7), _DIGITS),
        "month_score": round(_share_similarity(month[0], month[1], 12), _DIGITS),
    }


def _share_similarity(a: np.ndarray, b: np.ndarray, bins: int) -> float:
    gap = np.bincount(a, minlength=bins) / len(a) - np.bincount(b, minlength=bins) / len(b)
    return 1 - float(np.abs(gap).sum()) / 2


def _column(
    table: str,
    name: str,
    metric: Literal["ks_complement", "tv_complement"],
    score: float,
    real: Sequence[object] | np.ndarray,
    fake: Sequence[object] | np.ndarray,
) -> ColumnFidelity:
    return ColumnFidelity(
        table=table,
        column=name,
        metric=metric,
        score=round(score, _DIGITS),
        null_score=round(1 - abs(_null_rate(real) - _null_rate(fake)), _DIGITS),
    )


def _pairs[T](
    table: str,
    columns: Mapping[str, tuple[T, T]],
    similarity: Callable[[T, T, T, T], float | None],
    metric: Literal["correlation_similarity", "contingency_similarity"],
) -> list[PairFidelity]:
    names = list(columns)
    found = []
    for i, first in enumerate(names):
        for second in names[i + 1 :]:
            score = similarity(*columns[first], *columns[second])
            if score is not None:
                found.append(
                    PairFidelity(
                        table=table,
                        columns=(first, second),
                        metric=metric,
                        score=round(score, _DIGITS),
                    )
                )
    return found


def _null_rate(values: Sequence[object] | np.ndarray) -> float:
    if isinstance(values, np.ndarray):
        return float(np.isnan(values).mean()) if len(values) else 0.0
    return sum(v is None for v in values) / len(values) if len(values) else 0.0


def _ks_complement(real: np.ndarray, fake: np.ndarray) -> float | None:
    """1 - the two-sample Kolmogorov-Smirnov statistic over non-null values."""
    a, b = np.sort(real[~np.isnan(real)]), np.sort(fake[~np.isnan(fake)])
    if not len(a) or not len(b):
        return None
    grid = np.concatenate([a, b])
    gap = np.abs(
        np.searchsorted(a, grid, side="right") / len(a)
        - np.searchsorted(b, grid, side="right") / len(b)
    )
    return 1 - float(gap.max())


def _tv_complement(real: Sequence[object], fake: Sequence[object]) -> float | None:
    """1 - the total variation distance between the non-null label frequencies."""
    return _frequency_similarity(
        [v for v in real if v is not None], [v for v in fake if v is not None]
    )


def _frequency_similarity(real: Sequence[object], fake: Sequence[object]) -> float | None:
    if not real or not fake:
        return None
    p, q = Counter(real), Counter(fake)
    distance = sum(abs(p[k] / len(real) - q[k] / len(fake)) for k in p.keys() | q.keys()) / 2
    return 1 - distance


def _correlation_similarity(
    real_a: np.ndarray, fake_a: np.ndarray, real_b: np.ndarray, fake_b: np.ndarray
) -> float | None:
    """1 - |Δ Spearman correlation| / 2, over rows where both columns have a value."""
    real, fake = spearman(real_a, real_b), spearman(fake_a, fake_b)
    if real is None or fake is None:
        return None
    return 1 - abs(real - fake) / 2


def spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    both = ~np.isnan(a) & ~np.isnan(b)
    if both.sum() < 2:
        return None
    ranks_a = np.asarray(rankdata(a[both]), dtype=float)
    ranks_b = np.asarray(rankdata(b[both]), dtype=float)
    if ranks_a.std() == 0 or ranks_b.std() == 0:
        return None  # a constant column has no correlation
    return float(np.corrcoef(ranks_a, ranks_b)[0, 1])


def _contingency_similarity(
    real_a: Sequence[object],
    fake_a: Sequence[object],
    real_b: Sequence[object],
    fake_b: Sequence[object],
) -> float | None:
    """1 - the total variation distance between the joint label frequencies, over rows where
    both columns have a label."""
    return _frequency_similarity(_joint(real_a, real_b), _joint(fake_a, fake_b))


def _joint(a: Sequence[object], b: Sequence[object]) -> list[object]:
    return [(x, y) for x, y in zip(a, b, strict=True) if x is not None and y is not None]


def _cross_pairs(
    relationship: Relationship,
    source: Mapping[str, SourceTable],
    generated: Mapping[str, Mapping[str, Sequence[object]]],
    measured: Mapping[str, tuple[Mapping[str, _Numbers], Mapping[str, _Labels]]],
) -> list[CrossPairFidelity]:
    """Each measured parent column against each child column of its kind, over the child rows
    joined to their parent (issue 55). Rows with no parent drop out as nulls do."""
    r = relationship
    real_parent, real_child = source[r.parent].columns, source[r.child].columns
    if any(c not in real_parent for c in r.parent_columns) or any(
        c not in real_child for c in r.child_columns
    ):
        return []
    real = parent_rows(r, real_parent, real_child)
    fake = parent_rows(r, generated[r.parent], generated[r.child])
    (parent_numbers, parent_labels), (child_numbers, child_labels) = (
        measured[r.parent],
        measured[r.child],
    )

    def labels_at(values: Sequence[object], rows: np.ndarray) -> list[object]:
        return [None if i < 0 else values[i] for i in rows.tolist()]

    numbers = {
        name: (np.append(a, np.nan)[real], np.append(b, np.nan)[fake])
        for name, (a, b) in parent_numbers.items()
    }
    labels = {
        name: (labels_at(x, real), labels_at(y, fake)) for name, (x, y) in parent_labels.items()
    }
    described = r.describe()
    return _across(
        described, numbers, child_numbers, _correlation_similarity, "correlation_similarity"
    ) + _across(described, labels, child_labels, _contingency_similarity, "contingency_similarity")


def _across[T](
    relationship: str,
    parents: Mapping[str, tuple[T, T]],
    children: Mapping[str, tuple[T, T]],
    similarity: Callable[[T, T, T, T], float | None],
    metric: Literal["correlation_similarity", "contingency_similarity"],
) -> list[CrossPairFidelity]:
    return [
        CrossPairFidelity(
            relationship=relationship,
            columns=(parent, child),
            metric=metric,
            score=round(score, _DIGITS),
        )
        for parent, (real_p, fake_p) in parents.items()
        for child, (real_c, fake_c) in children.items()
        if (score := similarity(real_p, fake_p, real_c, fake_c)) is not None
    ]


def _children_similarity(
    relationship: Relationship,
    source: Mapping[str, SourceTable],
    generated: Mapping[str, Mapping[str, Sequence[object]]],
    scales: Mapping[str, float],
) -> float | None:
    """1 - KS between the source's and the copy's children-per-parent counts. When the child
    and the parent have different scales (issue 57), the copy's counts are divided by the
    child's scale over the parent's, so the shapes are compared, not the counts."""
    real = _children(
        relationship, source[relationship.parent].columns, source[relationship.child].columns
    )
    fake = _children(relationship, generated[relationship.parent], generated[relationship.child])
    if real is None or fake is None:
        return None
    ratio = scales.get(relationship.child, 1.0) / scales.get(relationship.parent, 1.0)
    return _ks_complement(real, fake / ratio)


def _children(
    relationship: Relationship,
    parent: Mapping[str, Sequence[object]],
    child: Mapping[str, Sequence[object]],
) -> np.ndarray | None:
    """How many child rows reference each parent row, childless parents included."""
    if any(c not in parent for c in relationship.parent_columns) or any(
        c not in child for c in relationship.child_columns
    ):
        return None
    counts = Counter(t for t in key_tuples(child, relationship.child_columns) if None not in t)
    keys = key_tuples(parent, relationship.parent_columns)
    return np.asarray([counts.get(k, 0) for k in keys if None not in k], dtype=float)
