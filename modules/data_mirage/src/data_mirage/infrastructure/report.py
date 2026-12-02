"""A SyntheticDataset's report, built from its stored record (tickets 107, 108).

The HTML page is one self-contained file: the record, the page's script and its style are
inlined, and a Content-Security-Policy forbids every network fetch. It shows scores and
counts only, never a value.
"""

import secrets
from importlib.resources import files
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from data_mirage.domain.model import SyntheticDataset

_TEMPLATES = files("data_mirage") / "infrastructure" / "templates"
_environment = Environment(
    loader=PackageLoader("data_mirage", "infrastructure/templates"),
    autoescape=select_autoescape(["html", "j2"]),
)


def _json(dataset: SyntheticDataset) -> str:
    return dataset.model_dump_json(indent=2) + "\n"


def _script_safe(json_text: str) -> str:
    """JSON that cannot close its `<script>` element, as in Schema Archaeologist's report."""
    return json_text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _asset(name: str) -> str:
    text = (_TEMPLATES / name).read_text(encoding="utf-8")
    if "</script" in text.lower():
        raise ValueError(f"{name} would close its inline <script> element")
    return text


def write_json_report(dataset: SyntheticDataset, directory: Path) -> Path:
    """Write `dataset.json`. A report is derived from the record, so it may be rewritten."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "dataset.json"
    path.write_text(_json(dataset), encoding="utf-8", newline="\n")
    return path


def write_html_report(dataset: SyntheticDataset, directory: Path) -> Path:
    """Write `dataset.html`, the offline page that draws the same record."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "dataset.html"
    html = _environment.get_template("dataset.html.j2").render(
        title=f"{dataset.data_source}: dataset {dataset.id}",
        nonce=secrets.token_urlsafe(16),
        data=_script_safe(_json(dataset)),
        style=_asset("dataset.css"),
        script=_asset("dataset.js"),
    )
    path.write_text(html, encoding="utf-8", newline="")
    return path
