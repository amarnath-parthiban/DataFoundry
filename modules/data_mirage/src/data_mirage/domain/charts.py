"""Aggregate charts of the source and the copula's copy, for the report (tickets 104, 107).

Values may appear here only as aggregates: histogram edges that are multiples of a rounded
step around the k-th smallest and k-th largest source values, and labels seen in at least k
source rows. No row, no extreme value and no rare label is kept.
"""

import math
from collections import Counter
from collections.abc import Callable, Mapping, Sequence

import numpy as np

from data_mirage.domain.fidelity import spearman
from data_mirage.domain.generation import Generated, as_numbers, number_decoder
from data_mirage.domain.model import (
    CategoryShares,
    Charts,
    Correlations,
    GenerationConfig,
    Histogram,
    SourceTable,
)

_BINS = 20  # about this many; the rounded step decides
_TOP_LABELS = 10
_DIGITS = 6


def chart(
    source: Mapping[str, SourceTable], generated: Generated, config: GenerationConfig
) -> Charts:
    k = config.rare_label_min_rows
    copies = {t.name: t.columns for t in generated.tables}
    histograms: list[Histogram] = []
    categories: list[CategoryShares] = []
    correlations: list[Correlations] = []
    for summary in generated.summaries:
        real, fake = source[summary.name].columns, copies[summary.name]
        numbers: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for name, method in summary.columns.items():
            if method not in ("marginal", "categorical") or name not in real:
                continue
            a, b = as_numbers(real[name]), as_numbers(fake[name])
            if method == "marginal" and a is not None and b is not None:
                numbers[name] = (a, b)
                if made := _histogram(summary.name, name, a, b, number_decoder(real[name]), k):
                    histograms.append(made)
            elif made_labels := _categories(summary.name, name, real[name], fake[name], k):
                categories.append(made_labels)
        if len(numbers) >= 2:
            names = tuple(numbers)
            correlations.append(
                Correlations(
                    table=summary.name,
                    columns=names,
                    source=_matrix([numbers[n][0] for n in names]),
                    synthetic=_matrix([numbers[n][1] for n in names]),
                )
            )
    return Charts(
        histograms=tuple(histograms), categories=tuple(categories), correlations=tuple(correlations)
    )


def _histogram(
    table: str,
    column: str,
    real: np.ndarray,
    fake: np.ndarray,
    decode: Callable[[float], object],
    k: int,
) -> Histogram | None:
    present = np.sort(real[~np.isnan(real)])
    if len(present) < 2 * k:
        return None
    low, high = float(present[k - 1]), float(present[len(present) - k])
    if high <= low:
        return None
    step = _nice_step((high - low) / _BINS)
    first, last = math.floor(low / step), math.ceil(high / step)
    if np.all(present == np.round(present)):  # whole numbers and dates: bins of whole steps
        step = max(step, 1.0)
        first, last = math.floor(low / step), math.floor(high / step) + 1
    edges = np.arange(first, last + 1) * step
    return Histogram(
        table=table,
        column=column,
        edges=tuple(_label(decode(float(e)), step) for e in edges),
        source=_binned(present, edges),
        synthetic=_binned(fake[~np.isnan(fake)], edges),
    )


def _nice_step(raw: float) -> float:
    """The smallest of 1, 2 or 5 times a power of ten that is at least `raw`."""
    power = 10.0 ** math.floor(math.log10(raw))
    return next(m * power for m in (1, 2, 5, 10) if m * power >= raw)


def _label(value: object, step: float) -> str:
    if isinstance(value, float):
        digits = max(0, -math.floor(math.log10(step)))
        return f"{value:.{digits}f}"
    return str(value)


def _binned(values: np.ndarray, edges: np.ndarray) -> tuple[float, ...]:
    if not len(values):
        return tuple(0.0 for _ in edges[1:])
    counts, _ = np.histogram(np.clip(values, edges[0], edges[-1]), bins=edges)
    return tuple(round(float(c) / len(values), _DIGITS) for c in counts)


def _categories(
    table: str, column: str, real: Sequence[object], fake: Sequence[object], k: int
) -> CategoryShares | None:
    seen = Counter(str(v) for v in real if v is not None)
    made = Counter(str(v) for v in fake if v is not None)
    if not seen:
        return None
    labels = [label for label, n in seen.most_common() if n >= k][:_TOP_LABELS]
    real_total, fake_total = seen.total(), made.total() or 1

    def shares(counts: Counter[str], total: int) -> tuple[float, ...]:
        return tuple(round(counts[label] / total, _DIGITS) for label in labels)

    source, synthetic = shares(seen, real_total), shares(made, fake_total)
    return CategoryShares(
        table=table,
        column=column,
        labels=tuple(labels),
        source=source,
        synthetic=synthetic,
        other_source=round(max(0.0, 1 - sum(source)), _DIGITS),
        other_synthetic=round(max(0.0, 1 - sum(synthetic)) if made else 0.0, _DIGITS),
    )


def _matrix(columns: list[np.ndarray]) -> tuple[tuple[float | None, ...], ...]:
    def cell(i: int, j: int) -> float | None:
        if i == j:
            return 1.0
        rho = spearman(columns[i], columns[j])
        return None if rho is None else round(rho, _DIGITS)

    return tuple(tuple(cell(i, j) for j in range(len(columns))) for i in range(len(columns)))
