"""An experimental differentially private generator behind the `Generator` port (issue #60,
ticket 109, ADR 0013). It is not the default, and it gives no guarantee for the whole dataset.

It follows DPCopula's Kendall variant (Li, Xiong and Jiang, EDBT 2014) on the columns the
built-in generator models. Per table, each column gets a noisy histogram and each pair of
columns a noisy Kendall's tau, which becomes the Gaussian copula's correlation through
sin(pi tau / 2). Half the table's epsilon goes to the histograms, split evenly over the
columns, and half to the taus, split evenly over the pairs. A table with one modelled column
spends all of it on that column. Two tables are neighbours when one row's values differ
(bounded differential privacy), so the row count is public. Under that definition each table's
noisy value shares and rank correlations are epsilon-DP for neighbours that agree on everything
listed below; a row that alone sets a column's range or holds a value no other row holds is not
protected.

Not private, so the guarantee assumes it public: each table's row count; keys and links, whose
children-per-parent counts are the source's own; the columns made at random (text shapes, byte
lengths); which columns are modelled, and how; each number, date or time column's range, which
sets its bins, and its decimal places; the set of values of each label column and of each
other column with at most `categorical_max_distinct` of them; the 80/20 split. A value under
`rare_label_min_rows` noisy rows is dropped, which is post-processing. A person with rows in
several tables, or several rows in one, spends epsilon once per row, and each generation from
the same source spends it again; nothing tracks the total. The record's fidelity scores,
privacy audit and charts are computed from the source, so they are not private: the guarantee,
where it holds, covers the written rows only.

The noise comes from the operating system's random source, never from the seed: anyone with the
recorded seed could subtract it. So the same seed does not give the same data. Drawing rows
from the noisy model is post-processing, and uses the seed.
"""

import dataclasses
import math
import random
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal

import numpy as np
from scipy.special import ndtr
from scipy.stats import kendalltau, rankdata

from data_mirage.domain.generation import (
    Generated,
    GenerationError,
    as_numbers,
    correlation_root,
    generate,
    number_decoder,
)
from data_mirage.domain.model import (
    Blueprint,
    GeneratedTable,
    GenerationConfig,
    Method,
    SourceTable,
    Table,
)

# Bins over a number, date or time column's range: equal-ratio when the maximum is over
# `_LONG_TAIL` times a positive minimum, so a long tail does not fill one bin.
BINS = 32
_LONG_TAIL = 100
# shortcut: floating-point noise from the OS random source, not an exact discrete sampler or
# snapping (Mironov 2012). expovariate starts from a 53-bit uniform, which caps each draw, so
# the guarantee is (epsilon, delta ~ 2^-53) at best; upgrade to an exact sampler before the
# generator leaves its experiment (ADR 0013).
_SYSTEM = random.SystemRandom()

Reader = Callable[[np.ndarray], list[object]]


def generate_dp(
    blueprint: Blueprint,
    source: Mapping[str, SourceTable],
    config: GenerationConfig,
    noise: random.Random = _SYSTEM,
) -> Generated:
    if config.epsilon is None:
        raise GenerationError("The dp generator needs an epsilon.")
    made = generate(
        blueprint, source, config.model_copy(update={"generator": "independent_marginals"})
    )
    tables = {t.name: t for t in blueprint.tables}
    return dataclasses.replace(
        made,
        tables=tuple(
            _resample(
                generated,
                tables[generated.name],
                summary.columns,
                source[generated.name],
                made.fitted[generated.name],
                config,
                np.random.default_rng([config.seed, index]),
                noise,
            )
            for index, (generated, summary) in enumerate(
                zip(made.tables, made.summaries, strict=True)
            )
        ),
    )


def _resample(
    generated: GeneratedTable,
    table: Table,
    methods: Mapping[str, Method],
    source: SourceTable,
    fitted: Sequence[int],
    config: GenerationConfig,
    rng: np.random.Generator,
    noise: random.Random,
) -> GeneratedTable:
    """The table with its modelled columns drawn from a noisy Gaussian copula."""
    assert config.epsilon is not None
    seen = {
        c.name: [values[i] for i in fitted]
        for c in table.columns
        if methods[c.name] in ("marginal", "categorical")
        and (values := source.columns.get(c.name)) is not None
    }
    names = [name for name, values in seen.items() if any(v is not None for v in values)]
    if not names or generated.rows == 0:
        return generated
    pairs = len(names) * (len(names) - 1) // 2
    per_column = (config.epsilon / 2 if pairs else config.epsilon) / len(names)
    orders, ties, readers = [], [], []
    for name in names:
        column = table.column(name)
        assert column is not None
        order, tied, read = _histogram(seen[name], column.nullable, per_column, config, noise)
        orders.append(order)
        ties.append(tied)
        readers.append(read)
    if pairs:
        root = correlation_root(noisy_correlation(orders, ties, config.epsilon / 2, noise))
        u = np.asarray(ndtr(rng.standard_normal((generated.rows, len(names))) @ root.T))
    else:
        u = rng.random((generated.rows, 1))
    columns = dict(generated.columns)
    for i, (name, read) in enumerate(zip(names, readers, strict=True)):
        columns[name] = read(u[:, i])
    return GeneratedTable(name=generated.name, columns=columns)


def _histogram(
    values: Sequence[object],
    nullable: bool,
    epsilon: float,
    config: GenerationConfig,
    noise: random.Random,
) -> tuple[np.ndarray, float, Reader]:
    """The column's order for Kendall's tau (nulls lowest), its tied pairs of rows estimated from
    the noisy histogram, and a reader of that histogram at uniform positions. Bin 0 holds the
    nulls. A label or boolean column, or a number, date or
    time column with at most `categorical_max_distinct` distinct values, has one bin per value,
    in order. Any other has `BINS` ranges of its range, read uniformly within: equal-width, or
    equal-ratio for a positive column whose maximum is over `_LONG_TAIL` times its minimum."""
    numbers = as_numbers(values)
    distinct = {v for v in values if v is not None}
    discrete = numbers is None or len(distinct) <= config.categorical_max_distinct
    if discrete:
        if numbers is None:
            names = sorted(distinct, key=str)
        else:
            position = dict(zip(values, numbers.tolist(), strict=True))
            names = sorted(distinct, key=position.__getitem__)
        index = {v: i + 1 for i, v in enumerate(names)}
        bins = np.asarray([0 if v is None else index[v] for v in values])
        order = bins.astype(float)
        size = len(names) + 1
    else:
        assert numbers is not None
        present = numbers[~np.isnan(numbers)]
        low, high = present.min(), present.max()
        spacing = np.geomspace if low > 0 and _LONG_TAIL * low < high else np.linspace
        edges = spacing(low, high, BINS + 1)
        inside = np.clip(np.searchsorted(edges, numbers, side="right"), 1, BINS)
        bins = np.where(np.isnan(numbers), 0, inside)
        order = np.nan_to_num(numbers, nan=-np.inf)
        size = BINS + 1
    counts = np.bincount(bins.astype(int), minlength=size)
    noisy = np.maximum(counts + geometric(size, epsilon, noise), 0).astype(float)
    if not nullable:
        noisy[0] = 0
    kept = noisy[1:]  # a view: the value bins
    top = int(np.argmax(kept))
    if discrete:  # as ticket 104 drops labels seen in fewer than k rows
        kept[kept < config.rare_label_min_rows] = 0
    if not kept.any():
        kept[top] = 1
    cdf = np.cumsum(noisy) / noisy.sum()
    lower = np.concatenate([[0.0], cdf[:-1]])
    # Pairs of rows tied on the column, from the noisy histogram, so free of budget: every bin
    # of a discrete column ties its rows, and only the null bin of a binned one.
    rows = noisy / noisy.sum() * len(values)
    tied = float((rows * np.maximum(rows - 1, 0) / 2)[: size if discrete else 1].sum())

    def which(u: np.ndarray) -> np.ndarray:
        return np.minimum(np.searchsorted(cdf, u, side="right"), size - 1)

    if discrete:
        decoded: list[object] = [None, *names]
        return order, tied, lambda u: [decoded[b] for b in which(u).tolist()]

    decode = number_decoder(values)
    whole = all(isinstance(v, int) for v in values if v is not None)
    exponents = [v.as_tuple().exponent for v in values if isinstance(v, Decimal)]
    digits = max((-e for e in exponents if isinstance(e, int)), default=None)

    def read(u: np.ndarray) -> list[object]:
        b = which(u)
        start = np.maximum(b - 1, 0)
        within = (u - lower[b]) / np.maximum(cdf[b] - lower[b], np.finfo(float).tiny)
        x = edges[start] + np.clip(within, 0, 1) * (edges[start + 1] - edges[start])
        if digits is not None:  # the source's decimal places, as the built-in generator keeps
            x = np.round(x, digits)
        return [
            None if i == 0 else round(v) if whole else decode(v)
            for i, v in zip(b.tolist(), x.tolist(), strict=True)
        ]

    return order, tied, read


def noisy_correlation(
    orders: Sequence[np.ndarray], ties: Sequence[float], epsilon: float, noise: random.Random
) -> np.ndarray:
    """The copula's correlation, sin(pi tau / 2) of each pair's noisy Kendall's tau. One row's
    change moves a tau-a by at most 4/n, so the noise goes on tau-a, with the pairs sharing
    `epsilon` evenly. Ties shrink tau-a, so it is then scaled up to a tau-b with `ties`, the
    tied pairs the noisy histograms estimate (post-processing)."""
    ranks = [np.asarray(rankdata(o), dtype=float) for o in orders]
    d, n = len(ranks), len(ranks[0])
    pairs = n * (n - 1) / 2
    scale = 4 / n * (d * (d - 1) / 2) / epsilon
    correlation = np.eye(d)
    for i in range(d):
        for j in range(i + 1, d):
            tau = tau_a(ranks[i], ranks[j]) + laplace(scale, noise)
            untied = (pairs - ties[i]) * (pairs - ties[j])
            if untied > 0:
                tau *= pairs / math.sqrt(untied)
            correlation[i, j] = correlation[j, i] = math.sin(math.pi / 2 * min(max(tau, -1), 1))
    return correlation


def tau_a(x: np.ndarray, y: np.ndarray) -> float:
    """Kendall's tau-a, (concordant - discordant pairs) / all pairs, from scipy's tau-b. Unlike
    tau-b, one row's change moves it by at most 4/n, however many ties there are."""
    pairs = len(x) * (len(x) - 1) / 2
    spread = math.sqrt((pairs - _tied_pairs(x)) * (pairs - _tied_pairs(y)))
    if spread == 0:
        return 0.0
    return float(kendalltau(x, y).statistic) * spread / pairs


def _tied_pairs(x: np.ndarray) -> float:
    _, counts = np.unique(x, return_counts=True)
    return float((counts * (counts - 1) / 2).sum())


def geometric(size: int, epsilon: float, noise: random.Random) -> np.ndarray:
    """Two-sided geometric noise, epsilon-DP for a histogram: changing one row's value moves two
    counts by one each, a sensitivity of 2."""
    scale = 2 / epsilon
    return np.asarray(
        [
            math.floor(noise.expovariate(1) * scale) - math.floor(noise.expovariate(1) * scale)
            for _ in range(size)
        ]
    )


def laplace(scale: float, noise: random.Random) -> float:
    return scale * (noise.expovariate(1) - noise.expovariate(1))
