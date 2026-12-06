"""Fidelity and the privacy audit against epsilon for the experimental `dp` generator (issue #60,
ticket 109, ADR 0013).

    uv run python scripts/dp_experiment.py reports/mirage/dp-experiment [benchmark ...]

Runs each benchmark (default: chinook and tpch, which are SQLite) with seeds 0, 1 and 2
through the built-in copula and through `dp` at each epsilon of a 1-2-5 grid from 0.1 to 10,
all against the same pass bar. PostgreSQL benchmarks (northwind, pagila, adventureworks) need
DATAFOUNDRY_BENCHMARK_DATABASE_URL. The DP noise comes from the OS random source, so a rerun
gives other numbers within about the spread shown. Writes into <out>, which must not exist:

    gaussian_copula/mirage_evaluation.json
    dp-<epsilon>/mirage_evaluation.json
    curves.json    per benchmark and generator, each measurement's mean, low and high over seeds
    curves.md      the same as tables
"""

import json
import os
import sys
import uuid
from pathlib import Path

from data_mirage import api as mirage

SEEDS = [0, 1, 2]
EPSILONS = [0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0]
FIDELITY = {
    "median_column_fidelity": "column",
    "median_pair_fidelity": "pair",
    "baseline_median_pair_fidelity": "baseline pair",
    "median_cross_pair_fidelity": "cross pair",
}
PRIVACY = {
    "max_exact_copy_rate": "exact copy",
    "max_rare_copy_excess": "rare-copy excess",
    "max_assessed_rare_copy_excess": "judged rare-copy excess",
    "max_dcr_share": "DCR share",
    "max_assessed_dcr_share": "judged DCR share",
    "max_assessed_membership_auc": "judged membership AUC",
}


def main() -> int:
    out = Path(sys.argv[1])
    names = sys.argv[2:] or ["chinook", "tpch"]
    if out.exists():
        print(f"{out} already exists; reports are never overwritten.", file=sys.stderr)
        return 2
    runs: list[tuple[mirage.GeneratorName, float | None]] = [("gaussian_copula", None)]
    runs += [("dp", epsilon) for epsilon in EPSILONS]
    curves: dict[str, list[dict[str, object]]] = {name: [] for name in names}
    for generator, epsilon in runs:
        label = generator if epsilon is None else f"dp-{epsilon:g}"
        report = mirage.evaluate_benchmarks(
            names,
            seeds=SEEDS,
            trace_id=uuid.uuid4().hex,
            server_url=os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL"),
            generator=generator,
            epsilon=epsilon,
        )
        print(mirage.write_mirage_evaluation(report, out / label), file=sys.stderr)
        for database in report.databases:
            curves[database.database].append(
                {
                    "generator": generator,
                    "epsilon": epsilon,
                    "passed": database.passed,
                    "missed": sorted({m for run in database.seeds for m in run.missed}),
                    "privacy_warnings": [run.privacy_warnings for run in database.seeds],
                    **{
                        field: spread.model_dump()
                        for field in [*FIDELITY, *PRIVACY, "seconds"]
                        if (spread := database.summary.get(field))
                    },
                }
            )
    (out / "curves.json").write_text(
        json.dumps({"seeds": SEEDS, "curves": curves}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    lines = [
        "# Data Mirage `dp` generator: fidelity and privacy risk against epsilon",
        "",
        f"Seeds {', '.join(map(str, SEEDS))}; each cell is the mean over seeds, with the range"
        " in brackets when it is wider than 0.01. Epsilon is the budget per table. `-` means"
        " nothing was measured. Ticket 109 and ADR 0013 say what the guarantee covers.",
    ]
    for name, rows in curves.items():
        for title, fields in (("Fidelity", FIDELITY), ("Privacy audit", PRIVACY)):
            lines += [
                "",
                f"## {name}: {title.lower()}",
                "",
                "| epsilon | " + " | ".join(fields.values()) + " | pass | missed |",
                "|" + "---|" * (len(fields) + 3),
            ]
            for row in rows:
                budget = row["epsilon"]
                missed = row["missed"]
                assert isinstance(missed, list)
                lines.append(
                    f"| {'copula (no DP)' if budget is None else budget} | "
                    + " | ".join(_cell(row.get(field)) for field in fields)
                    + f" | {'yes' if row['passed'] else 'no'} | {', '.join(missed) or '-'} |"
                )
    (out / "curves.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))
    return 0


def _cell(spread: object) -> str:
    if not isinstance(spread, dict):
        return "-"
    mean, low, high = spread["mean"], spread["low"], spread["high"]
    return f"{mean:.3f}" + (f" [{low:.3f}, {high:.3f}]" if high - low > 0.01 else "")


if __name__ == "__main__":
    sys.exit(main())
