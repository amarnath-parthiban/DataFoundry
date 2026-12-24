"""Roadmap S3.6: how far a table's own rows go over the rare-copy bound by chance alone.

    uv run python scripts/rare_copy_margin.py chinook=<copy.db> northwind=<copy.db> tpch=<sf0.1.db>

Each table is split in two at random. One half plays the source, with a fifth of it held out as
in a run, and the other half plays the copy. Those rows are real and were never fitted on, so
whatever goes over the bound is noise. Reads SQLite copies of benchmarks, read-only, and prints
a Markdown table of aggregates; no value leaves the process. It changes no bar: the margin is
the maintainer's decision (MD-05).
"""

import argparse
from collections.abc import Mapping

import numpy as np

from data_mirage.domain.generation import generate
from data_mirage.domain.model import Blueprint, GenerationConfig, SourceTable, TableSummary
from data_mirage.domain.privacy import _MEASURED, _copy_rates, _encode, _match, _wilson
from data_mirage.evaluation import harness
from data_mirage.infrastructure.catalog import blueprint_tables, source_ref
from data_mirage.infrastructure.reader import DuckDbValueReader
from schema_archaeologist import api as sa

CONFIG = GenerationConfig()


def excesses(real: SourceTable, summary: TableSummary, splits: int) -> tuple[int, np.ndarray]:
    """Held-out rows per split, and each split's rare-copy rate minus its bound."""
    names = [n for n, m in summary.columns.items() if m in _MEASURED and n in real.columns]
    half = real.rows // 2
    held = int(half * CONFIG.holdout_share)
    if not names or held < CONFIG.rare_copy_min_held_out_rows:
        return held, np.empty(0)
    codes = np.column_stack([_encode(real.columns[n], real.columns[n])[0] for n in names])
    combo, counts, _ = _match(codes, codes)
    rng = np.random.default_rng(0)
    found = []
    for _ in range(splits):
        order = rng.permutation(real.rows)
        source, copy = order[:half], order[half:]
        in_source = np.bincount(combo[source], minlength=len(counts))
        match = np.where(in_source[combo[copy]] > 0, combo[copy], -1)
        _, rate, natural = _copy_rates(
            combo[source],
            in_source,
            match,
            np.arange(held, half),
            np.arange(held),
            CONFIG.rare_label_min_rows,
        )
        found.append(rate - _wilson(natural, held)[1])
    return held, np.array(found)


def tables(name: str, path: str) -> tuple[Mapping[str, SourceTable], tuple[TableSummary, ...]]:
    truth = sa.load_benchmark(name).ground_truth
    keys, relationships = harness._ground_truth(
        [(k.asset, k.columns) for k in truth.keys],
        [(r.from_asset, r.from_columns, r.to_asset, r.to_columns) for r in truth.relationships],
    )
    source = sa.add_source(sa.in_memory(), name=name, url=f"sqlite:///{path}")
    structure = sa.take_snapshot(sa.in_memory(), source, None).snapshot.structure
    blueprint = Blueprint(
        tables=blueprint_tables(structure), keys=keys, relationships=relationships
    )
    with DuckDbValueReader().open(source_ref(source), None) as session:
        data = {t.name: session.read(t) for t in blueprint.tables}
    # Which columns the audit measures is the generator's choice, so it is asked.
    return data, generate(blueprint, data, CONFIG).summaries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("copies", nargs="+", metavar="benchmark=path", help="a SQLite copy")
    parser.add_argument("--splits", type=int, default=200)
    args = parser.parse_args()
    print("| Source | Table | Held-out rows | Over the bound | Median | 99th percentile | Most |")
    print("|---|---|---|---|---|---|---|")
    for copy in args.copies:
        name, path = copy.split("=", 1)
        data, summaries = tables(name, path)
        for summary in summaries:
            held, over = excesses(data[summary.name], summary, args.splits)
            if len(over):
                middle, high = np.percentile(over, [50, 99])
                print(
                    f"| {name} | {summary.name} | {held:,} | {np.mean(over > 0):.1%}"
                    f" | {middle:+.5f} | {high:+.5f} | {over.max():+.5f} |",
                    flush=True,
                )


if __name__ == "__main__":
    main()
