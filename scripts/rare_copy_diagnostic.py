"""Issue #52: why AdventureWorks `sales.currencyrate` misses the rare-copy bar, and what each
mitigation costs. Prints a Markdown table of aggregates only; no value leaves the process.

    uv run python scripts/rare_copy_diagnostic.py <CurrencyRate.csv> [--seeds 10]

The CSV is the tab-separated table from the pinned AdventureWorks archive, unpacked into the
benchmark cache when the benchmark is prepared (`work/adventureworks-*/CurrencyRate.csv`). The
table is generated on its own, without its two currency foreign keys, which the copula never
models. Variants patch the generator in this process only.
"""

import argparse
import statistics
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from unittest.mock import patch

import numpy as np

from data_mirage.domain import generation
from data_mirage.domain.fidelity import measure
from data_mirage.domain.model import (
    Blueprint,
    Column,
    Family,
    GenerationConfig,
    Key,
    SourceTable,
    Table,
)
from data_mirage.domain.privacy import audit

NAME = "sales.currencyrate"
MEASURED = ("currencyratedate", "averagerate", "endofdayrate", "modifieddate")
FAMILIES: dict[str, Family] = {
    "currencyrateid": "integer",
    "currencyratedate": "temporal",
    "averagerate": "decimal",
    "endofdayrate": "decimal",
    "modifieddate": "temporal",
}
Generator = Literal["gaussian_copula", "independent_marginals"]
Root = Callable[[np.ndarray], np.ndarray]
At = Callable[[np.ndarray, np.ndarray], list[float]]
ROOT, AT = generation._correlation_root, generation._at


def _load(path: Path) -> SourceTable:
    rows = [line.rstrip("\n").split("\t") for line in path.read_text(encoding="utf-8").splitlines()]
    return SourceTable(
        rows=len(rows),
        columns={
            "currencyrateid": [int(r[0]) for r in rows],
            "currencyratedate": [datetime.fromisoformat(r[1]) for r in rows],
            "averagerate": [Decimal(r[4]) for r in rows],
            "endofdayrate": [Decimal(r[5]) for r in rows],
            "modifieddate": [datetime.fromisoformat(r[6]) for r in rows],
        },
    )


BLUEPRINT = Blueprint(
    tables=(
        Table(
            name=NAME,
            columns=tuple(
                Column(name=n, data_type=f.upper(), family=f, nullable=False)
                for n, f in FAMILIES.items()
            ),
        ),
    ),
    keys=(Key(table=NAME, columns=("currencyrateid",), primary=True),),
)


def _capped(cap: float) -> Callable[[np.ndarray], np.ndarray]:
    """The copula's correlations shrunk to at most `cap` in size."""

    def root(scores: np.ndarray) -> np.ndarray:
        with np.errstate(invalid="ignore", divide="ignore"):
            c = np.nan_to_num(np.atleast_2d(np.corrcoef(scores, rowvar=False)), nan=0.0)
        c = np.clip(c, -cap, cap)
        np.fill_diagonal(c, 1.0)
        values, vectors = np.linalg.eigh(c)
        r = vectors * np.sqrt(np.clip(values, 1e-9, None))
        return np.asarray(r / np.sqrt((r**2).sum(axis=1))[:, None])

    return root


def _smoothed(rng: np.random.Generator) -> Callable[[np.ndarray, np.ndarray], list[float]]:
    """Marginals drawn near, not on, source values: uniform noise across half the gap to the
    neighbouring distinct values."""

    def at(ordered: np.ndarray, u: np.ndarray) -> list[float]:
        base = np.asarray(AT(ordered, u))
        distinct = np.unique(ordered)
        if len(distinct) < 2:
            return [float(x) for x in base]
        i = np.clip(np.searchsorted(distinct, base), 1, len(distinct) - 1)
        noise = rng.uniform(-0.5, 0.5, len(base)) * (distinct[i] - distinct[i - 1])
        return [float(x) for x in base + noise]

    return at


def _key(columns: Mapping[str, Sequence[object]], i: int) -> tuple[object, ...]:
    """A row's measured values, as the privacy audit compares them."""
    return tuple(
        float(v) if isinstance(v, Decimal) else v for v in (columns[c][i] for c in MEASURED)
    )


def _row(source: SourceTable, label: str, seeds: range, generator: Generator) -> str:
    keys = [_key(source.columns, i) for i in range(source.rows)]
    rare = Counter(keys)
    runs = []
    for seed in seeds:
        config = GenerationConfig(seed=seed, generator=generator)
        made = generation.generate(BLUEPRINT, {NAME: source}, config)
        risk = audit({NAME: source}, made, config).tables[0]
        fidelity = measure(config.generator, {NAME: source}, made)
        fake = made.tables[0].columns
        copies = Counter(_key(fake, j) for j in range(made.tables[0].rows))
        fitted = set(made.fitted[NAME])
        # Synthetic copies of each part's rare combinations, per row of that part.
        per_row = [
            sum(copies[keys[i]] for i in part if rare[keys[i]] < config.rare_label_min_rows)
            / len(part)
            for part in (fitted, set(range(source.rows)) - fitted)
        ]
        assert risk.rare_copy_rate is not None
        assert risk.rare_copy_bound is not None
        runs.append(
            (
                risk.rare_copy_rate,
                risk.rare_copy_rate > risk.rare_copy_bound,
                statistics.median(p.score for p in fidelity.pairs),
                min(p.score for p in fidelity.pairs),
                min(c.score for c in fidelity.columns),
                *per_row,
            )
        )
    r = np.asarray(runs, dtype=float)
    return (
        f"| {label} | {r[:, 0].mean():.3%} ({r[:, 0].min():.3%} to {r[:, 0].max():.3%}) "
        f"| {int(r[:, 1].sum())} of {len(r)} | {r[:, 2].mean():.3f} | {r[:, 3].mean():.3f} "
        f"| {r[:, 4].mean():.3f} | {r[:, 5].mean():.5f} | {r[:, 6].mean():.5f} |"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv", type=Path)
    parser.add_argument("--seeds", type=int, default=10)
    args = parser.parse_args()
    source, seeds = _load(args.csv), range(args.seeds)
    copula: Generator = "gaussian_copula"
    variants: list[tuple[str, Generator, Root, At]] = [
        ("Gaussian copula (0.1.0)", copula, ROOT, AT),
        ("Independent marginals", "independent_marginals", ROOT, AT),
        *((f"Copula, correlation capped at {c}", copula, _capped(c), AT) for c in (0.95, 0.9, 0.8)),
        ("Copula, smoothed marginals", copula, ROOT, _smoothed(np.random.default_rng(52))),
    ]
    print(
        "| Variant | Rare-copy rate, mean (range) | Over bound | Median pair | Min pair "
        "| Min column | Copies per fitted row | Copies per held-out row |"
    )
    print("|---|---|---|---|---|---|---|---|")
    for label, generator, root, at in variants:
        with (
            patch.object(generation, "_correlation_root", root),
            patch.object(generation, "_at", at),
        ):
            print(_row(source, label, seeds, generator))


if __name__ == "__main__":
    main()
