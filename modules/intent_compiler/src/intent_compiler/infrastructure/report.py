"""`plan.json` and `plan.html`, `plan_run.json` and `plan_run.html`, and the page a `report` Step
writes (ticket 410, ADR 0012).

Each page is one self-contained file with no script and a Content-Security-Policy that forbids
every fetch. Every name, title, Request and value is escaped: a person or a model chose them,
and a reported value comes from the source.
"""

import json
from collections.abc import Sequence
from pathlib import Path

from intent_compiler.application.lineage import lineage_jsonl
from intent_compiler.application.report import PlanReport, PlanRunReport, step_summary
from report_kit import environment

_environment = environment("intent_compiler", "infrastructure/templates")


def write_plan_report(report: PlanReport, directory: Path) -> tuple[Path, Path]:
    """`plan.json` and `plan.html` in `directory`, which must not exist yet."""
    directory.mkdir(parents=True)
    json_path = directory / "plan.json"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    html_path = directory / "plan.html"
    html = _environment.get_template("plan.html.j2").render(report=report, summary=step_summary)
    html_path.write_text(html, encoding="utf-8", newline="\n")
    return json_path, html_path


def write_run_report(report: PlanRunReport, directory: Path) -> tuple[Path, Path, Path]:
    """`plan_run.json`, `plan_run.html` and the run's OpenLineage events, `openlineage.jsonl`
    (issue #187), in `directory`, which must not exist yet."""
    directory.mkdir(parents=True)
    json_path = directory / "plan_run.json"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    html_path = directory / "plan_run.html"
    html = _environment.get_template("plan_run.html.j2").render(
        report=report, summary=step_summary, payload=_payload
    )
    html_path.write_text(html, encoding="utf-8", newline="\n")
    lineage_path = directory / "openlineage.jsonl"
    lineage_path.write_text(lineage_jsonl(report), encoding="utf-8", newline="\n")
    return json_path, html_path, lineage_path


def render_table(
    title: str, columns: Sequence[str], rows: Sequence[tuple[object, ...]], total: int
) -> str:
    """The page of a `report` Step: its title and its first rows, in the Step's order."""
    return _environment.get_template("table.html.j2").render(
        title=title, columns=columns, rows=rows, total=total, cell=_cell
    )


def _cell(value: object) -> str:
    return "" if value is None else str(value)


def _payload(payload: dict[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, default=str)
