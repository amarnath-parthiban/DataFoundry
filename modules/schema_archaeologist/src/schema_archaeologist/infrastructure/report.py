"""Report writers: the run's JSON export and its offline HTML page, the same pair for a diff of
two runs, the evaluation's page (ticket 009), and the document made to be sent (ticket 517).

The HTML page is one self-contained file: the run's JSON, the page's script and style and the
vendored Cytoscape.js are inlined, and a Content-Security-Policy forbids every network fetch.
"""

import secrets
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

from report_kit import environment
from schema_archaeologist.application.report import RunDiff, RunReport
from schema_archaeologist.domain.document import CERTAINTY, PURPOSE, Document

CYTOSCAPE = "cytoscape-3.35.0.min.js"

_TEMPLATES = files("schema_archaeologist") / "infrastructure" / "templates"
_environment = environment("schema_archaeologist", "infrastructure/templates")


def _json(report: RunReport) -> str:
    return report.model_dump_json(indent=2)


def script_safe(json_text: str) -> str:
    """JSON that cannot close its `<script>` element: `<`, `>` and `&` only occur in strings,
    where the escapes decode back to the same text."""
    return json_text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _asset(name: str) -> str:
    text = (_TEMPLATES / name).read_text(encoding="utf-8")
    if "</script" in text.lower():
        raise ValueError(f"{name} would close its inline <script> element")
    return text


def write_json_report(report: RunReport, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "run.json"
    path.write_text(_json(report), encoding="utf-8", newline="")
    return path


def write_html_report(report: RunReport, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "run.html"
    html = _environment.get_template("run.html.j2").render(
        title=f"{report.source_name}: run {report.run.id}",
        nonce=secrets.token_urlsafe(16),
        values=report.run.metadata.values_line(),
        checks=report.run.metadata.checks_line(),
        undecided=report.run.metadata.undecided_line(),
        data=script_safe(_json(report)),
        style=_asset("run.css"),
        script=_asset("run.js"),
        cytoscape=_asset(f"vendor/{CYTOSCAPE}"),
    )
    path.write_text(html, encoding="utf-8", newline="")
    return path


def write_document(document: Document, directory: Path) -> Path:
    """`document.html`, readable without script. It has no JSON beside or inside it, so that it
    holds nothing that it does not show."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "document.html"
    html = _environment.get_template("document.html.j2").render(
        document=document,
        certainty=CERTAINTY,
        purpose=PURPOSE,
        made_at=datetime.now(UTC),
        nonce=secrets.token_urlsafe(16),
        style=_asset("document.css"),
        script=_asset("document.js"),
    )
    path.write_text(html, encoding="utf-8", newline="")
    return path


def write_diff(diff: RunDiff, directory: Path) -> tuple[Path, Path]:
    """`diff.json` and `diff.html`, an offline page drawn without script."""
    directory.mkdir(parents=True, exist_ok=True)
    json_path, html_path = directory / "diff.json", directory / "diff.html"
    json_path.write_text(diff.model_dump_json(indent=2), encoding="utf-8", newline="")
    html = _environment.get_template("diff.html.j2").render(
        title=f"{diff.source_name}: run {diff.old_run.id} to run {diff.new_run.id}",
        diff=diff,
        style=_asset("run.css"),
    )
    html_path.write_text(html, encoding="utf-8", newline="")
    return json_path, html_path


def write_evaluation_page(document: str, directory: Path, title: str) -> Path:
    """`evaluation.html`: the evaluation report's JSON (`document`) drawn as one offline page.
    It takes the JSON, not the report type: the evaluation layer sits above this one."""
    path = directory / "evaluation.html"
    html = _environment.get_template("evaluation.html.j2").render(
        title=title,
        nonce=secrets.token_urlsafe(16),
        data=script_safe(document),
        style=_asset("evaluation.css"),
        script=_asset("evaluation.js"),
    )
    path.write_text(html, encoding="utf-8", newline="")
    return path
