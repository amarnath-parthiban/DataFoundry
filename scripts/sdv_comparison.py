"""Data Mirage's copula against SDV's per-table Gaussian copula (issue #63, ADR 0011).

    uv sync --extra sdv
    uv run python scripts/sdv_comparison.py reports/mirage/sdv-comparison

Needs the `sdv` extra and DATAFOUNDRY_BENCHMARK_DATABASE_URL (a PostgreSQL maintenance database
URL). Runs the five benchmarks with seeds 0, 1 and 2 through each generator against the same
pass bar. Writes into <out>, which must not exist:

    gaussian_copula/mirage_evaluation.json
    sdv/mirage_evaluation.json
    comparison.md    fidelity, privacy and time, side by side
"""

import os
import sys
import uuid
from pathlib import Path

from data_mirage import api as mirage
from schema_archaeologist import api as sa

SEEDS = [0, 1, 2]
GENERATORS: tuple[mirage.GeneratorName, ...] = ("gaussian_copula", "sdv")
COLUMNS = {
    "median_column_fidelity": "column fidelity",
    "median_pair_fidelity": "pair fidelity",
    "max_rare_copy_excess": "rare-copy excess",
    "max_dcr_share": "DCR share",
    "seconds": "seconds",
}


def main() -> int:
    out = Path(sys.argv[1])
    if out.exists():
        print(f"{out} already exists; reports are never overwritten.", file=sys.stderr)
        return 2
    server_url = os.environ["DATAFOUNDRY_BENCHMARK_DATABASE_URL"]
    reports = {}
    for generator in GENERATORS:
        report = mirage.evaluate_benchmarks(
            sa.benchmark_names(),
            seeds=SEEDS,
            trace_id=uuid.uuid4().hex,
            server_url=server_url,
            generator=generator,
        )
        print(mirage.write_mirage_evaluation(report, out / generator))
        reports[generator] = report

    lines = [
        "# Data Mirage copula against SDV",
        "",
        f"Seeds {', '.join(map(str, SEEDS))}; each cell is the mean over seeds. Same pass bar"
        f" (version {reports['sdv'].pass_bar.version}) for both. SDV is"
        " `GaussianCopulaSynthesizer` per table on the columns Data Mirage models; keys, links"
        " and the 20% holdout are Data Mirage's (ADR 0011).",
        "",
        "| benchmark | generator | pass | " + " | ".join(COLUMNS.values()) + " | missed |",
        "|" + "---|" * (len(COLUMNS) + 4),
    ]
    for name in sa.benchmark_names():
        for generator, report in reports.items():
            database = next(d for d in report.databases if d.database == name)
            cells = [
                f"{spread.mean:.3f}" if (spread := database.summary.get(field)) else "-"
                for field in COLUMNS
            ]
            missed = sorted({m for run in database.seeds for m in run.missed})
            lines.append(
                f"| {name} | {generator} | {'yes' if database.passed else 'no'} | "
                + " | ".join(cells)
                + f" | {', '.join(missed) or '-'} |"
            )
    (out / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
