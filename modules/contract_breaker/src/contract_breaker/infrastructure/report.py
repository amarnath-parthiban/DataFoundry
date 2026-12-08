"""`contract_run.json` and the offline `contract_run.html` (ticket 309, ADR 0012).

One self-contained file with no script and a Content-Security-Policy that forbids every fetch;
every name, message, URL and body is escaped, since a service under test chose them.
"""

from pathlib import Path

from contract_breaker.application.report import ContractRunReport
from contract_breaker.domain.violation import CREDENTIAL_HEADERS, REPLAYS
from report_kit import environment

_environment = environment("contract_breaker", "infrastructure/templates")
# The replay file is opaque and long; `contract replay` reads it from the store.
_EXCLUDE = {"run": {"violations": {"__all__": {"engine_replay"}}}}


def write_run_report(report: ContractRunReport, directory: Path) -> tuple[Path, Path]:
    """`contract_run.json` and `contract_run.html`, rebuilt from the stored run, so writing them
    again writes the same content."""
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / "contract_run.json"
    html_path = directory / "contract_run.html"
    json_path.write_text(
        report.model_dump_json(indent=2, exclude=_EXCLUDE) + "\n", encoding="utf-8", newline="\n"
    )
    html = _environment.get_template("contract_run.html.j2").render(
        report=report, replays=REPLAYS, credentials=sorted(CREDENTIAL_HEADERS), text=_text
    )
    html_path.write_text(html, encoding="utf-8", newline="\n")
    return json_path, html_path


def _text(body: bytes | None) -> str:
    if not body:
        return ""
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return f"({len(body)} bytes, not UTF-8 text; contract_run.json has them in base64)"
