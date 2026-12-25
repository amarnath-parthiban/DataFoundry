"""Pipeline Autopsy's release reports (docs/RELEASE.md): ticket 206's benchmark and the demo.

    uv run python scripts/autopsy_reports.py reports/autopsy/v<version>

Results of two sets are never pooled. Needs no app database and no LLM; downloads Chinook on first
use. Writes into <out>, which must not exist:

    <pipeline>/development/   autopsy_evaluation.json and .html: every Failure scenario at each
                              magnitude and three seeds, and the healthy controls, against pass
                              bar version 1; <pipeline> is chinook_daily or chinook_marts
    <pipeline>/holdout/       the same with unseen seeds and magnitudes, run once per release
                              (ticket 206)
    recorded/                 recorded.json: events from a real Airflow (S4.1), with no pass bar
    demo/                     investigation.json and .html for ticket 209's worked example
"""

import shutil
import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path
from uuid import uuid4

import recorded_autopsy

from datafoundry_cli.code_commit import code_commit
from pipeline_autopsy import api


def main() -> int:
    out = Path(sys.argv[1])
    if out.exists():
        print(f"{out} already exists; release reports are never overwritten.", file=sys.stderr)
        return 2

    # The example first: when it does not hold there is no release, and the holdout stays sealed.
    with tempfile.TemporaryDirectory(prefix="datafoundry-autopsy-release-") as scratch:
        demo = Path(scratch) / "demo"
        script = Path(__file__).with_name("demo_autopsy.py")
        run = subprocess.run(  # noqa: S603
            [sys.executable, str(script), str(demo)], capture_output=True, text=True, check=False
        )
        print(run.stdout, end="")
        if run.returncode != 0:
            print(run.stderr, file=sys.stderr)
            return run.returncode
        shutil.copytree(demo / "report", out / "demo")

    commit = code_commit()
    recorded_autopsy.main(["--out", str(out / "recorded")])
    for workflow, split in product(("chinook_daily", "chinook_marts"), ("development", "holdout")):
        report = api.evaluate(
            trace_id=uuid4().hex,
            code_commit=commit,
            holdout=split == "holdout",
            workflow=workflow,
        )
        api.write_autopsy_evaluation(report, out / workflow / split)
        verdict = "pass" if report.passed else "MISS"
        print(f"{workflow} {split}  {verdict}  {', '.join(report.missed)}")
        for sure in report.decisions:
            print(f"  {sure}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
