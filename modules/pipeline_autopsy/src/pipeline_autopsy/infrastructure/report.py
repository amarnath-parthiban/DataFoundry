"""`investigation.json` and the offline `investigation.html` (ticket 209).

The page follows the other report pages' rules: one self-contained file, a Content-Security-Policy
that forbids every fetch, and every name inserted as escaped text. It has no script: the lineage
graph is an inline SVG laid out here, one column per depth.
"""

from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from pipeline_autopsy.application.report import InvestigationReport, ReportNode
from pipeline_autopsy.reconstruction.workflow import NodeId

_environment = Environment(
    loader=PackageLoader("pipeline_autopsy", "infrastructure/templates"),
    autoescape=select_autoescape(["html", "j2"]),
)

_BOX_W, _BOX_H, _GAP_X, _GAP_Y, _PAD = 190, 44, 60, 18, 12


@dataclass(frozen=True)
class _Box:
    node: ReportNode
    label: str
    x: int
    y: int


@dataclass(frozen=True)
class _Layout:
    width: int
    height: int
    boxes: tuple[_Box, ...]
    edges: tuple[str, ...]  # SVG path data


def _label(node: NodeId) -> str:
    """`job:<name>` shows its name; `dataset:<namespace>/<name>` its last path segment."""
    name = node.split(":", 1)[1]
    return name if node.startswith("job:") else name.rsplit("/", 1)[-1]


def _layout(report: InvestigationReport) -> _Layout:
    parents: dict[NodeId, list[NodeId]] = {}
    for upstream, downstream in report.edges:
        parents.setdefault(downstream, []).append(upstream)
    depth: dict[NodeId, int] = {}
    for node in report.nodes:  # upstream first, so every parent's depth is known
        depth[node.id] = 1 + max((depth[p] for p in parents.get(node.id, [])), default=-1)
    rows: dict[int, int] = {}
    boxes = []
    for node in report.nodes:
        column = depth[node.id]
        row = rows.get(column, 0)
        rows[column] = row + 1
        x = _PAD + column * (_BOX_W + _GAP_X)
        y = _PAD + row * (_BOX_H + _GAP_Y)
        boxes.append(_Box(node, _label(node.id), x, y))
    at = {box.node.id: box for box in boxes}
    edges = []
    for upstream, downstream in report.edges:
        a, b = at[upstream], at[downstream]
        x1, y1 = a.x + _BOX_W, a.y + _BOX_H // 2
        x2, y2 = b.x, b.y + _BOX_H // 2
        middle = (x1 + x2) // 2
        edges.append(f"M{x1},{y1} C{middle},{y1} {middle},{y2} {x2},{y2}")
    columns = max(depth.values(), default=0) + 1
    tallest = max(rows.values(), default=1)
    return _Layout(
        width=2 * _PAD + columns * _BOX_W + (columns - 1) * _GAP_X,
        height=2 * _PAD + tallest * _BOX_H + (tallest - 1) * _GAP_Y,
        boxes=tuple(boxes),
        edges=tuple(edges),
    )


def write_investigation_report(report: InvestigationReport, directory: Path) -> tuple[Path, Path]:
    """`investigation.json`, the whole report, and `investigation.html`. Both are rebuilt from
    the stored Investigation, so writing them again writes the same content."""
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / "investigation.json"
    html_path = directory / "investigation.html"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    html = _environment.get_template("investigation.html.j2").render(
        report=report,
        layout=_layout(report),
        box_w=_BOX_W,
        box_h=_BOX_H,
        threshold=report.investigation.config.threshold,
    )
    html_path.write_text(html, encoding="utf-8", newline="\n")
    return json_path, html_path
