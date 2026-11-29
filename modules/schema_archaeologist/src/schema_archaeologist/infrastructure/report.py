"""Report writer. JSON for now; the offline HTML page (ticket 009) comes next."""

from pathlib import Path

from schema_archaeologist.application.report import RunReport


def write_json_report(report: RunReport, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "run.json"
    path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return path
