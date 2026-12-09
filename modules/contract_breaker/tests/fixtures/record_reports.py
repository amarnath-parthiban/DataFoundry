"""Record the pinned Schemathesis's reports and crash files for the parser test (ADR 0017).

Run again whenever the pin moves:
`uv run python modules/contract_breaker/tests/fixtures/record_reports.py`.
The sample runs with the four defects the parser test expects on, and a made-up Authorization
header. Passing scenarios are dropped from the ndjson to keep the file small; every other event
is kept as written. The crash files are kept as written too, response bodies and all: the test
checks the parser drops them.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from contract_breaker.application.run import sample_settings
from contract_breaker.evaluation.sample_service import SPEC_PATH, create_app, serve
from contract_breaker.infrastructure.schemathesis_cli import _command, _prepare

HERE = Path(__file__).parent
RECORDED = frozenset(
    {
        "book_title_server_error",
        "author_without_name",
        "book_delete_undocumented_status",
        "book_negative_year_accepted",
    }
)
TOKEN_ENV = "CONTRACTBREAKER_FIXTURE_TOKEN"  # noqa: S105 - a variable name
# Made up; the test checks it never survives parsing.
TOKEN = "Bearer fixture-secret-7f3a9c"  # noqa: S105


def main() -> None:
    settings = sample_settings(seed=0).model_copy(update={"auth_header_env": TOKEN_ENV})
    with tempfile.TemporaryDirectory() as tmp, serve(create_app(RECORDED)) as url:
        work = Path(tmp)
        spec, config = _prepare(work, SPEC_PATH.read_text(encoding="utf-8"), settings)
        reports = work / "reports"
        subprocess.run(  # noqa: S603 - the adapter's own command
            _command(str(spec), url, settings, config, reports),
            cwd=work,
            env={**os.environ, TOKEN_ENV: TOKEN},
            capture_output=True,
            check=False,
        )
        summary = next(reports.glob("*.json")).read_text(encoding="utf-8")
        kept = [
            line
            for line in next(reports.glob("*.ndjson")).read_text(encoding="utf-8").splitlines()
            if _failed(json.loads(line))
        ]
        crashes = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted((work / "cache").rglob("*.json"))
            if path.name != "manifest.json"
        ]
    (HERE / "st_4.35.0_report.json").write_text(summary, encoding="utf-8", newline="\n")
    (HERE / "st_4.35.0_events.ndjson").write_text(
        "\n".join(kept) + "\n", encoding="utf-8", newline="\n"
    )
    (HERE / "st_4.35.0_crashes.json").write_text(
        json.dumps(crashes, indent=1) + "\n", encoding="utf-8", newline="\n"
    )


def _failed(event: dict[str, object]) -> bool:
    finished = event.get("ScenarioFinished")
    return not isinstance(finished, dict) or finished.get("status") == "failure"


if __name__ == "__main__":
    main()
