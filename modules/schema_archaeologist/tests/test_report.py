"""The run report: run.json and the offline run.html that embeds the same document."""

import hashlib
import json
import sqlite3
from html.parser import HTMLParser
from pathlib import Path

import pytest

from schema_archaeologist import api
from schema_archaeologist.infrastructure.report import CYTOSCAPE, script_safe

# A table name that would end the page's <script> element if it were not escaped.
HOSTILE = "</script><img src=x onerror=alert(1)>"
# sha256 of cytoscape.min.js 3.35.0 from https://registry.npmjs.org/cytoscape/-/cytoscape-3.35.0.tgz
CYTOSCAPE_SHA256 = "71fa9ebec21a7ca2c40cff6aacc30d1f6464e363662ad4b2c197e1adc770cd94"


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.data: dict[str, str] = {}
        self._in: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        self._in = dict(attrs).get("id") if tag == "script" else None

    def handle_data(self, data: str) -> None:
        if self._in:
            self.data[self._in] = self.data.get(self._in, "") + data

    def handle_endtag(self, tag: str) -> None:
        self._in = None


@pytest.fixture
def report(tmp_path: Path) -> api.RunReport:
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(f"""
            CREATE TABLE customer (customer_id INTEGER PRIMARY KEY, email TEXT);
            CREATE TABLE "{HOSTILE}" (order_id INTEGER PRIMARY KEY, customer_id INTEGER);
        """)
        connection.executemany(
            "INSERT INTO customer VALUES (?, ?)", [(i, f"c{i}") for i in range(20)]
        )
        connection.executemany(
            f'INSERT INTO "{HOSTILE}" VALUES (?, ?)',  # noqa: S608 - a fixed test name
            [(i, i % 20) for i in range(60)],
        )
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    run = api.analyze(adapters, source, None, trace_id="a" * 32)
    return api.build_report(adapters, run.id)


def test_html_embeds_the_same_document_as_run_json(report: api.RunReport, tmp_path: Path) -> None:
    json_path = api.write_json_report(report, tmp_path)
    html_path = api.write_html_report(report, tmp_path)

    page = _Page()
    page.feed(html_path.read_text(encoding="utf-8"))
    embedded = json.loads(page.data["run-data"])
    assert embedded == json.loads(json_path.read_text(encoding="utf-8"))
    assert any(c.get("asset") == f"main.{HOSTILE}" for c in embedded["claims"])
    values = report.run.metadata.values_line()
    assert f'<p id="values" class="meta">{values}</p>' in html_path.read_text("utf-8")
    line = report.run.metadata.checks_line()
    assert line.startswith("Checks: ")
    assert line.endswith(" 0 failed.")
    assert f'<p id="checks" class="meta">{line}</p>' in html_path.read_text(encoding="utf-8")


def test_html_is_offline_and_untrusted_names_cannot_escape_the_data(
    report: api.RunReport, tmp_path: Path
) -> None:
    text = api.write_html_report(report, tmp_path).read_text(encoding="utf-8")
    page = _Page()
    page.feed(text)

    assert HOSTILE not in text
    (policy,) = [
        a["content"] or ""
        for t, a in page.tags
        if t == "meta" and a.get("http-equiv") == "Content-Security-Policy"
    ]
    assert "default-src 'none'" in policy
    nonce = policy.split("'nonce-")[1].split("'")[0]
    scripts = [a for t, a in page.tags if t == "script"]
    assert all(a.get("nonce") == nonce for a in scripts if a.get("type") != "application/json")
    assert not [a for t, a in page.tags if t == "img"]
    for _, attrs in page.tags:
        assert not attrs.get("src"), f"src={attrs.get('src')}"
        href = attrs.get("href") or ""
        # Links stay on the page, or open the run's JSON beside it.
        assert not href or href.startswith("#") or href == "run.json", f"href={href}"
    assert "url(http" not in text


def test_script_safe_json_round_trips() -> None:
    value = {"name": "</script><b>&amp;</b>"}
    text = script_safe(json.dumps(value))
    assert not {"<", ">", "&"} & set(text)
    assert json.loads(text) == value


def test_vendored_cytoscape_is_the_pinned_file() -> None:
    from importlib.resources import files

    vendored = files("schema_archaeologist") / "infrastructure" / "templates" / "vendor"
    data = (vendored / CYTOSCAPE).read_bytes()
    assert hashlib.sha256(data).hexdigest() == CYTOSCAPE_SHA256


def test_each_table_has_a_role_whose_evidence_holds_no_source_value(report: api.RunReport) -> None:
    roles = [c for c in report.claims if isinstance(c, api.InferredRole)]

    assert sorted(r.asset for r in roles) == sorted(report.run.metadata.row_counts)
    for role in roles:
        assert set(role.evidence.observations) == {"row_count"}
        assert all(isinstance(v, float) for v in role.evidence.features.values())
        assert "c1" not in role.message
