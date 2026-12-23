"""Data Mirage's release reports (docs/RELEASE.md): the full evaluation and the Pagila round trip.

    uv run python scripts/mirage_reports.py reports/mirage/v<version>

Needs DATAFOUNDRY_BENCHMARK_DATABASE_URL (a PostgreSQL maintenance database URL). Uses
in-memory app state. Writes into <out>, which must not exist:

    mirage_evaluation.json   five benchmarks, seeds 0, 1 and 2, against the pass bar and,
                             once, its version "2" (issue #51)
    pagila/round_trip.txt    the round-trip demo's comparison (ticket 107)
    pagila/dataset/          dataset.json and dataset.html for the synthetic copy
    pagila/source/           run.json and run.html for stripped Pagila
    pagila/synthetic/        run.json and run.html for the stripped synthetic copy

The synthetic SQLite files stay in a temporary directory and are never committed.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from data_mirage import api as mirage
from datafoundry_cli.code_commit import code_commit
from schema_archaeologist import api as sa

SEEDS = [0, 1, 2]
DEMO = "pagila"  # the round trip ticket 107 names


def main() -> int:
    out = Path(sys.argv[1])
    if out.exists():
        print(f"{out} already exists; release reports are never overwritten.", file=sys.stderr)
        return 2
    server_url = os.environ["DATAFOUNDRY_BENCHMARK_DATABASE_URL"]

    report = mirage.evaluate_benchmarks(
        sa.benchmark_names(),
        seeds=SEEDS,
        trace_id=uuid.uuid4().hex,
        code_commit=code_commit(),
        server_url=server_url,
        # Issue #51: the first release under pass bar version "3" reports version "2" beside it.
        # Drop this after that release.
        compared_bar=mirage.PASS_BAR_V2,
    )
    print(mirage.write_mirage_evaluation(report, out))
    for database in report.databases:
        missed = sorted({bar for run in database.seeds for bar in run.missed})
        seconds = [run.seconds for run in database.seeds]
        state = "pass" if database.passed else "MISS"
        print(f"{state}  {database.database}: seconds {seconds}; missed {missed or 'none'}")
        if report.compared_bar is not None:
            before = sorted({bar for run in database.seeds for bar in run.compared_missed or ()})
            state = "pass" if database.compared_passed else "MISS"
            print(
                f"      under version {report.compared_bar.version}: {state}; "
                f"missed {before or 'none'}"
            )

    with tempfile.TemporaryDirectory(prefix="datafoundry-mirage-release-") as scratch:
        demo = Path(scratch) / DEMO
        script = Path(__file__).with_name("demo_mirage.py")
        # The demo exits 1 when a Relationship is lost or gained; that is a result, not a failure.
        run = subprocess.run(  # noqa: S603
            [sys.executable, str(script), str(demo), DEMO],
            capture_output=True,
            text=True,
            check=False,
        )
        if run.returncode not in (0, 1):
            print(run.stderr, file=sys.stderr)
            return run.returncode
        target = out / DEMO
        for part in ("dataset", "source", "synthetic"):
            shutil.copytree(demo / part, target / part)
        comparison = run.stdout[run.stdout.index(f"{DEMO}, seed") :]
        (target / "round_trip.txt").write_text(comparison, encoding="utf-8", newline="\n")
        print(comparison, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
