"""ContractBreaker's release reports (docs/RELEASE.md): ticket 308's benchmark and the demo.

    uv run python scripts/contract_reports.py reports/contract/v<version>

Needs no app database, no benchmark database and no LLM. Writes into <out>, which must not exist:

    development/   contract_evaluation.json and .html: the 18 development defects and the clean
                   control, 3 seeds, against pass bar version 1
    holdout/       the same for the 6 sealed holdout defects, run once per release (ticket 308)
    demo/          contract_run.json and .html, junit.xml and test_contract_run.py for ticket
                   309's worked example (the 500 on POST /books)
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from contract_breaker import api as contract
from datafoundry_cli.code_commit import code_commit


def main() -> int:
    out = Path(sys.argv[1])
    if out.exists():
        print(f"{out} already exists; release reports are never overwritten.", file=sys.stderr)
        return 2
    workers = max(1, (os.cpu_count() or 2) // 2)

    commit = code_commit()
    for split in ("development", "holdout"):
        evaluation = contract.evaluate(split, workers=workers, code_commit=commit)
        contract.write_evaluation(evaluation, out / split)
        for criterion in evaluation.criteria:
            state = "pass" if criterion.passed else "MISS"
            print(f"{split}  {state}  {criterion.name}: {criterion.detail}")

    with tempfile.TemporaryDirectory(prefix="datafoundry-contract-release-") as scratch:
        demo = Path(scratch) / "demo"
        script = Path(__file__).with_name("demo_contractbreaker.py")
        run = subprocess.run(  # noqa: S603
            [sys.executable, str(script), str(demo)], capture_output=True, text=True, check=False
        )
        print(run.stdout, end="")
        if run.returncode != 0:
            # The example not holding is a failure of the release, not a result to publish.
            print(run.stderr, file=sys.stderr)
            return run.returncode
        shutil.copytree(demo / "report", out / "demo")
    _strip_local_paths(out / "demo")
    return 0


def _strip_local_paths(directory: Path) -> None:
    """The reports are published, so this machine's paths (and the user name in them) are not."""
    root = Path(__file__).resolve().parent.parent
    places = {str(root): ".", tempfile.gettempdir(): "%TEMP%"}
    for path in directory.iterdir():
        text = path.read_text(encoding="utf-8")
        for local, shown in places.items():
            text = text.replace(local, shown).replace(local.replace("\\", "\\\\"), shown)
        path.write_text(text, encoding="utf-8", newline="\n")
    home = str(Path.home())
    forms = (home, home.replace("\\", "\\\\"))
    leaked = [p.name for p in directory.iterdir() if any(f in p.read_text("utf-8") for f in forms)]
    if leaked:
        raise SystemExit(f"a local path is left in {leaked}")


if __name__ == "__main__":
    sys.exit(main())
