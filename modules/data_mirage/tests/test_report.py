"""The dataset report: dataset.json and the offline dataset.html that embeds the same record."""

import json
import sqlite3
from html.parser import HTMLParser
from pathlib import Path

import pytest

from data_mirage import api
from schema_archaeologist import api as sa

# A table name that would end the page's <script> element if it were not escaped.
HOSTILE = "</script><img src=x onerror=alert(1)>"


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
def dataset(tmp_path: Path) -> api.SyntheticDataset:
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(f"""
            CREATE TABLE customer (customer_id INTEGER PRIMARY KEY, tier TEXT, age INTEGER);
            CREATE TABLE "{HOSTILE}" (order_id INTEGER PRIMARY KEY,
                customer_id INTEGER REFERENCES customer (customer_id), total REAL);
        """)
        connection.executemany(
            "INSERT INTO customer VALUES (?, ?, ?)",
            [(i, "vip" if i == 0 else ["gold", "silver"][i % 2], 20 + i % 30) for i in range(40)],
        )
        connection.executemany(
            f'INSERT INTO "{HOSTILE}" VALUES (?, ?, ?)',  # noqa: S608 - a fixed test name
            [(i, i % 40, i * 1.5) for i in range(120)],
        )
    connection.close()
    adapters = sa.in_memory()
    source = sa.add_source(adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    sa.take_snapshot(adapters, source, None)
    run = sa.analyze(adapters, source, None, trace_id="a" * 32)
    return api.generate(
        adapters,
        run.id,
        datasets=api.in_memory(),
        password_of=lambda _: None,
        trace_id="a" * 32,
        out=tmp_path / "copy.sqlite",
    ).dataset


def test_html_embeds_the_same_record_as_dataset_json(
    dataset: api.SyntheticDataset, tmp_path: Path
) -> None:
    json_path = api.write_json_report(dataset, tmp_path)
    page = _Page()
    page.feed(api.write_html_report(dataset, tmp_path).read_text(encoding="utf-8"))

    embedded = json.loads(page.data["dataset-data"])
    assert embedded == json.loads(json_path.read_text(encoding="utf-8"))
    assert f"main.{HOSTILE}" in {t["name"] for t in embedded["tables"]}
    assert dataset.relationships


def test_html_is_offline_and_untrusted_names_cannot_escape_the_data(
    dataset: api.SyntheticDataset, tmp_path: Path
) -> None:
    text = api.write_html_report(dataset, tmp_path).read_text(encoding="utf-8")
    page = _Page()
    page.feed(text)

    assert HOSTILE not in text
    assert "not a privacy guarantee" in text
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
        # Links stay on the page, or open the record beside it.
        assert not href or href.startswith("#") or href == "dataset.json", f"href={href}"
    assert "gold" in text  # a label in at least k source rows may show in a chart
    assert "vip" not in text  # a label in one source row may not


def test_the_record_and_page_report_unique_columns(
    dataset: api.SyntheticDataset, tmp_path: Path
) -> None:
    # Every order's total differs, under no Key (issue 53).
    for fidelity in (dataset.fidelity, dataset.baseline_fidelity):
        assert fidelity is not None
        assert fidelity.unique_columns is not None
        assert [(u.column, u.kept) for u in fidelity.unique_columns] == [("total", True)]
        assert fidelity.uniqueness_preserved == 1
    assert 'id="unique"' in api.write_html_report(dataset, tmp_path).read_text(encoding="utf-8")

    # A record written before issue 53 has neither field, and still reads.
    old = json.loads(dataset.model_dump_json())
    for fidelity in (old["fidelity"], old["baseline_fidelity"]):
        del fidelity["unique_columns"], fidelity["uniqueness_preserved"]
    assert api.SyntheticDataset.model_validate(old).fidelity.unique_columns is None


def test_the_record_and_page_report_date_order_and_seasonality(
    dataset: api.SyntheticDataset, tmp_path: Path
) -> None:
    # The shop has no date column: both measures are empty, not missing (issue 62).
    assert dataset.fidelity.date_orders == ()
    assert dataset.fidelity.seasonality == ()
    page = api.write_html_report(dataset, tmp_path).read_text(encoding="utf-8")
    assert 'id="orders"' in page
    assert 'id="seasonality"' in page

    # A record written before issue 62 has neither field, and still reads.
    old = json.loads(dataset.model_dump_json())
    for fidelity in (old["fidelity"], old["baseline_fidelity"]):
        del fidelity["date_orders"], fidelity["seasonality"]
    read = api.SyntheticDataset.model_validate(old).fidelity
    assert read.date_orders is None
    assert read.seasonality is None
