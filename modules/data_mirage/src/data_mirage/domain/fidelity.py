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

from data_mirage.domain.generation import Generated, as_numbers
from data_mirage.domain.model import (
    ColumnFidelity,
    Fidelity,
    PairFidelity,
    Relationship,
    RelationshipFidelity,
    SourceTable,
)

_MEASURED = {"marginal", "categorical"}
_DIGITS = 6


def measure(
    generator: Literal["gaussian_copula", "independent_marginals"],
    source: Mapping[str, SourceTable],
    generated: Generated,
) -> Fidelity:
    tables = {t.name: t.columns for t in generated.tables}
    columns: list[ColumnFidelity] = []
    pairs: list[PairFidelity] = []
    for summary in generated.summaries:
        real, fake = source[summary.name].columns, tables[summary.name]
        numbers: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        labels: dict[str, tuple[Sequence[object], Sequence[object]]] = {}
        for name, method in summary.columns.items():
            if method not in _MEASURED or name not in real:
                continue
            encoded = (as_numbers(real[name]), as_numbers(fake[name]))
            if method == "marginal" and encoded[0] is not None and encoded[1] is not None:
                numbers[name] = (encoded[0], encoded[1])
            else:
                labels[name] = (real[name], fake[name])
        for name, (a, b) in numbers.items():
            if (score := _ks_complement(a, b)) is not None:
                columns.append(_column(summary.name, name, "ks_complement", score, a, b))
        for name, (x, y) in labels.items():
            if (score := _tv_complement(x, y)) is not None:
                columns.append(_column(summary.name, name, "tv_complement", score, x, y))
        pairs += _pairs(summary.name, numbers, _correlation_similarity, "correlation_similarity")
        pairs += _pairs(summary.name, labels, _contingency_similarity, "contingency_similarity")
    relationships = [
        RelationshipFidelity(relationship=r.describe(), score=round(score, _DIGITS))
        for r in generated.relationships
        if (score := _children_similarity(r, source, tables)) is not None
    ]
    return Fidelity(
        generator=generator,
        columns=tuple(columns),
        pairs=tuple(pairs),
        relationships=tuple(relationships),
    )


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


def _children_similarity(
    relationship: Relationship,
    source: Mapping[str, SourceTable],
    generated: Mapping[str, Mapping[str, Sequence[object]]],
) -> float | None:
    """1 - KS between the source's and the copy's children-per-parent counts."""
    real = _children(
        relationship, source[relationship.parent].columns, source[relationship.child].columns
    )
    fake = _children(relationship, generated[relationship.parent], generated[relationship.child])
    if real is None or fake is None:
        return None
    return _ks_complement(real, fake)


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
    # shortcut: matches values by equality, so a source whose child and parent columns hold
    # different types (an inferred Relationship between int and text) counts no children.
    counts = Counter(
        t
        for t in zip(*(child[c] for c in relationship.child_columns), strict=True)
        if None not in t
    )
    keys = zip(*(parent[c] for c in relationship.parent_columns), strict=True)
    return np.asarray([counts.get(k, 0) for k in keys if None not in k], dtype=float)
