"""The document made to be sent: what it says, what it must never hold, and that it is one offline
page that works without script."""

import json
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st
from playwright.sync_api import expect, sync_playwright

from schema_archaeologist import api
from schema_archaeologist.domain.claims import Evidence, FindingKind
from schema_archaeologist.domain.document import (
    CERTAINTY,
    PURPOSE,
    REASONS,
    STRONG_CONFIDENCE,
    Certainty,
    Document,
    Doubt,
    Sheet,
    Table,
    build_document,
    by_use,
    say,
)
from schema_archaeologist.domain.features import KEY_FEATURES, RELATIONSHIP_FEATURES
from schema_archaeologist.domain.graph import build_graph
from schema_archaeologist.domain.profiles import CheckCounts
from schema_archaeologist.domain.runs import RunMetadata
from schema_archaeologist.domain.undecided import LACKING, PRESENT, held_back_by
from schema_archaeologist.domain.verdicts import Decision, identity
from schema_archaeologist.evaluation import benchmarks
from schema_archaeologist.infrastructure.models import load_model

HOSTILE = "</script><img src=x onerror=alert(1)>"
MODEL, MODEL_SHA256 = load_model()
BEST = {n: float(n not in PRESENT) for n in (*KEY_FEATURES, *RELATIONSHIP_FEATURES)}
SHOP = {
    "main.customer": ["customer_id", "email"],
    "main.orders": ["order_id", "customer_id", "buyer"],
}


# ---- What it says: built from claims, without a database. ----


def _key(asset: str, *columns: str, confidence: float = 0.9, **more: Any) -> api.InferredKey:
    fields: dict[str, Any] = {"evidence": Evidence(features=BEST), "matches_declared": False} | more
    return api.InferredKey(
        id=uuid4(), asset=asset, columns=columns, confidence=confidence, **fields
    )


def _join(
    column: str = "customer_id",
    child: str = "main.orders",
    parent: str = "main.customer",
    confidence: float = 0.9,
    missing: int = 0,
    **more: Any,
) -> api.InferredRelationship:
    evidence = Evidence(
        features=BEST | more.pop("features", {}),
        observations={"dependent_distinct": 1200, "missing_distinct": missing},
    )
    return api.InferredRelationship(
        id=uuid4(),
        dependent_asset=child,
        dependent_columns=(column,),
        referenced_asset=parent,
        referenced_columns=("customer_id",),
        confidence=confidence,
        matches_declared=False,
        evidence=evidence,
        **more,
    )


def _finding(
    kind: FindingKind, *columns: str, parent: str | None = None, **counts: float
) -> api.Finding:
    return api.Finding(
        id=uuid4(),
        finding=kind,
        asset="main.orders",
        columns=columns,
        referenced_asset=parent,
        referenced_columns=("customer_id",) if parent else (),
        confidence=1.0,
        evidence=Evidence(observations=counts),
        message="not for the reader",
    )


def _document(
    claims: Sequence[api.Claim],
    decisions: Mapping[UUID, Decision] | None = None,
    tables: Mapping[str, list[str]] = SHOP,
    failed: int = 0,
    data_type: str = "INTEGER",
    **declared: Any,
) -> Document:
    structure = api.SnapshotStructure.model_validate(
        {
            "assets": [
                {
                    "qualified_name": name,
                    "kind": "view" if name.startswith("main.v_") else "table",
                    "columns": [
                        {"name": c, "ordinal": n, "data_type": data_type, "nullable": True}
                        for n, c in enumerate(columns)
                    ],
                }
                for name, columns in tables.items()
            ],
            **declared,
        }
    )
    snapshot = api.SchemaSnapshot(
        id=UUID(int=1),
        data_source_id=UUID(int=2),
        taken_at=datetime(2027, 1, 1, tzinfo=UTC),
        content_hash=structure.content_hash(),
        structure=structure,
    )
    counts = CheckCounts(checked=10, capped=0, failed={"DataError": failed} if failed else {})
    run = api.AnalysisRun.model_construct(
        id=UUID(int=3),
        algorithm_version="0.3.0",
        started_at=datetime(2027, 1, 1, 9, 30, tzinfo=UTC),
        config=api.RunConfig(model=MODEL, model_sha256=MODEL_SHA256),
        metadata=RunMetadata(
            trace_id="a" * 32,
            checks={"composite_key": counts, "relationship": CheckCounts(checked=0)},
        ),
    )
    decisions = decisions or {}
    by_subject = {identity(c): decisions[c.id] for c in claims if c.id in decisions}
    return build_document(
        "shop", structure, build_graph(snapshot, run, claims, by_subject), run, claims, decisions
    )


def _sheet(document: Document, name: str) -> Sheet:
    (found,) = [s for s in document.sheets if s.table.name == name]
    return found


def _asked(document: Document) -> list[str]:
    return ["".join(q.doubt.question) for q in document.questions]


def _levels(document: Document) -> dict[Certainty, int]:
    return {level: n for level, n in document.joins.items() if n}


def test_every_stored_reason_finding_and_role_has_plain_words() -> None:
    assert REASONS.keys() == {*LACKING, *PRESENT, None}
    assert PURPOSE.keys() == {*get_args(api.AssetRole), None}
    assert CERTAINTY.keys() == set(get_args(Certainty))
    for words in (*REASONS.values(), *PURPOSE.values()):
        assert words
        assert not re.search(r"Key|Relationship|claim|select|scor|confidence|\d", words)


CUSTOMER = "main.customer"
# One of each kind, filled as `derive_findings` would.
FINDINGS = {
    f.finding: f
    for f in (
        _finding("orphaned_values", "customer_id", parent=CUSTOMER, missing_distinct=3),
        _finding("declared_key_violated", "order_id", row_count=9, distinct_count=8),
        _finding("declared_relationship_violated", "customer_id", parent=CUSTOMER),
        _finding("asset_without_key", row_count=9),
        _finding("dead_column", "buyer", row_count=9, null_count=9),
        _finding("suspicious_declared_link", "customer_id", parent=CUSTOMER, type_mismatch=1),
        _finding("duplicated_attribute", "buyer", parent=CUSTOMER, joined_rows=9),
        _finding("history_gap_or_overlap", "customer_id", "order_id", "buyer", gap_count=2),
        _finding("denormalized_columns", "customer_id", "buyer", row_count=9),
    )
}


@pytest.mark.parametrize("kind", get_args(FindingKind))
def test_a_finding_is_an_open_question_until_a_verdict_settles_it(kind: FindingKind) -> None:
    finding = FINDINGS[kind]  # a new kind needs a line there, and words in `_finding`
    join = _join()

    (question,) = _document([join, finding]).questions
    text = "".join(question.doubt.question)
    assert question.doubt.table.name == "orders"
    assert text.endswith("?")
    assert question.doubt.reasons
    assert "{" not in text + "".join(map("".join, question.doubt.reasons))
    assert "not for the reader" not in str(question)

    accepted = _document([join, finding], {finding.id: "accept"})
    assert not accepted.questions
    assert _sheet(accepted, "orders").confirmed == (question.doubt,)
    rejected = _document([join, finding], {finding.id: "reject"})
    assert not rejected.questions
    assert not _sheet(rejected, "orders").confirmed


def test_a_rejected_join_takes_the_questions_about_it_along() -> None:
    about = [f for f in FINDINGS.values() if f.referenced_asset]
    join = _join()
    assert len(_document([join, *about]).questions) == len(about) == 4
    assert not _document([join, *about], {join.id: "reject"}).questions


@pytest.mark.parametrize(
    ("confidence", "decision", "level"),
    [
        (0.99, None, "strong"),
        (STRONG_CONFIDENCE, None, "strong"),
        (STRONG_CONFIDENCE - 0.001, None, "probable"),
        (0.51, "accept", "confirmed"),
        (0.99, "reject", None),
    ],
)
def test_only_a_person_or_the_database_makes_a_join_certain(
    confidence: float, decision: Decision | None, level: Certainty | None
) -> None:
    join = _join(confidence=confidence)
    document = _document([join], {join.id: decision} if decision else {})
    assert _levels(document) == ({level: 1} if level else {})
    (orders, customer) = (_sheet(document, t) for t in ("orders", "customer"))
    assert [j.certainty for j in (*orders.joins, *customer.joins)] == ([level] * 2 if level else [])
    assert customer.used_by == len(document.most_used) == (level is not None)


def test_a_declared_join_and_key_say_so_unless_a_person_rejected_them() -> None:
    declared: dict[str, Any] = {
        "keys": [
            {"asset": "main.customer", "columns": ["email"], "kind": "unique"},
            {"asset": "main.customer", "columns": ["customer_id"], "kind": "primary"},
        ],
        "relationships": [
            {
                "from_asset": "main.orders",
                "from_columns": ["customer_id"],
                "to_asset": "main.customer",
                "to_columns": ["customer_id"],
            }
        ],
    }
    join = _join(confidence=0.3, tier="undecided")
    unclaimed, claimed = _document([], **declared), _document([join], **declared)
    for document in (unclaimed, claimed):
        assert _levels(document) == {"declared": 1}
        assert not document.questions
        keys = _sheet(document, "customer").keys
        # The primary key comes first.
        assert [(k.columns, k.certainty) for k in keys] == [
            (("customer_id",), "declared"),
            (("email",), "declared"),
        ]
    assert _sheet(unclaimed, "orders").joins[0].matched is None
    assert not _document([join], {join.id: "reject"}, **declared).joins


def test_an_undecided_join_is_asked_about_until_something_settles_its_columns() -> None:
    key = _key("main.customer", "customer_id")
    maybe = _join("buyer", confidence=0.4, tier="undecided", features={"names_referenced_table": 0})
    document = _document([key, maybe])
    assert not document.joins
    (question,) = document.questions
    assert "".join(question.doubt.question) == ("Does orders.buyer point to customer.customer_id?")
    assert ["".join(r) for r in question.doubt.reasons] == [
        "The values fit, but the column name does not match the table.",
        "1,200 of 1,200 distinct values exist in the other table.",
    ]

    partly = _join("buyer", confidence=0.4, tier="undecided", missing=2)
    (question,) = _document([partly]).questions
    assert ["".join(r) for r in question.doubt.reasons] == [
        "Most of the values fit, but the signs are too weak to be sure.",
        "1,198 of 1,200 distinct values exist in the other table.",
        "It is also not certain that customer.customer_id identifies a row there.",
    ]

    assert not _document([key, maybe], {maybe.id: "reject"}).questions
    assert not _document([key, maybe], {key.id: "reject"}).questions
    accepted = _document(
        [key, maybe, _join("buyer", parent="main.orders", confidence=0.3, tier="undecided")],
        {maybe.id: "accept"},
    )
    assert _levels(accepted) == {"confirmed": 1}
    assert not accepted.questions


def test_an_undecided_key_is_asked_about_until_the_table_has_one() -> None:
    maybe = _key("main.orders", "order_id", "buyer", confidence=0.4, tier="undecided")
    without = FINDINGS["asset_without_key"]
    document = _document([maybe, without])
    assert _asked(document) == [
        "Is order_id, buyer what identifies a row of orders?",
        "What identifies a row of orders? Is the table still used?",
    ]
    assert not _sheet(document, "orders").keys
    accepted = _document([maybe, without], {maybe.id: "accept"})
    assert not accepted.questions
    assert [k.certainty for k in _sheet(accepted, "orders").keys] == ["confirmed"]


def test_a_rejected_key_takes_the_joins_to_it_along() -> None:
    key, join = _key("main.customer", "customer_id"), _join()
    document = _document([key, join], {key.id: "reject"})
    assert not document.joins
    assert not _sheet(document, "customer").keys
    # A join that a person accepted stands on its own.
    both = _document([key, join], {key.id: "reject", join.id: "accept"})
    assert _levels(both) == {"confirmed": 1}


def test_a_role_is_likely_until_a_person_accepts_it() -> None:
    role = api.InferredRole(
        id=uuid4(),
        asset="main.orders",
        role="fact",
        confidence=0.7,
        evidence=Evidence(),
        message="",
    )
    decided: list[dict[UUID, Decision]] = [{}, {role.id: "accept"}, {role.id: "reject"}]
    sheets = [_sheet(_document([role], decisions), "orders") for decisions in decided]
    assert [(s.role, s.role_confirmed) for s in sheets] == [
        ("fact", False),
        ("fact", True),
        (None, False),
    ]


def test_a_self_reference_is_no_use_by_another_table() -> None:
    document = _document([_join("buyer", child="main.customer")])
    customer = _sheet(document, "customer")
    assert (len(customer.joins), customer.used_by, document.most_used) == (1, 0, ())
    # A question about its columns is still asked.
    copied = _finding("duplicated_attribute", "buyer", parent="main.orders", joined_rows=9)
    assert len(_document([_join("buyer", parent="main.orders"), copied]).questions) == 1


def test_a_schema_is_named_only_when_there_are_several() -> None:
    assert [s.table.name for s in _document([]).sheets] == ["customer", "orders"]
    several = _document([], tables={"b.x": ["c"], "a.x": ["c"], "A.y": ["c"]})
    assert [s.table.name for s in several.sheets] == ["a.x", "A.y", "b.x"]


def test_a_column_type_does_not_list_the_values_it_allows() -> None:
    def type_of(data_type: str) -> str:
        return _sheet(_document([], data_type=data_type), "customer").columns[0][1]

    assert type_of("ENUM('gold', 'it''s (silver)')") == "ENUM"
    assert type_of('VARCHAR(20) COLLATE "de"') == "VARCHAR"
    assert type_of("DECIMAL(12, 2)") == "DECIMAL(12, 2)"


@given(st.lists(st.tuples(st.sampled_from("aBcd"), st.integers(0, 3)), max_size=12))
def test_questions_about_the_most_used_tables_come_first(
    asked: list[tuple[str, int]],
) -> None:
    used = {Table(name, name): users for name, users in asked}
    doubts = [Doubt(Table(name, name), str(n), say("?"), ()) for n, (name, _) in enumerate(asked)]
    questions = by_use(doubts, used)
    assert [q.number for q in questions] == list(range(1, len(asked) + 1))
    assert sorted((q.doubt for q in questions), key=lambda d: int(d.subject)) == doubts
    order = [(-q.used_by, q.doubt.table.name.casefold()) for q in questions]
    assert order == sorted(order)
    assert all(q.used_by == used[q.doubt.table] for q in questions)


def test_a_name_cannot_pass_for_a_gap_in_the_words() -> None:
    assert say("Does {} point to {}?", "{}", "a{}") == ("Does ", "{}", " point to ", "a{}", "?")
    with pytest.raises(ValueError, match="zip"):
        say("Is {} used?")


def test_the_reason_is_the_one_the_run_stored(
    school: tuple[benchmarks.Benchmark, Path],
) -> None:
    state = api.in_memory()
    source = api.add_source(state, name="school", url=f"sqlite:///{school[1].as_posix()}")
    api.take_snapshot(state, source, None)
    run = api.analyze(state, source, None, trace_id="a" * 32)
    undecided = api.build_report(state, run.id).undecided
    assert undecided
    for claim in undecided:
        model = run.config.model
        weights = model.keys if isinstance(claim, api.InferredKey) else model.relationships
        feature = held_back_by(claim.evidence.features, weights)
        assert feature
        assert (LACKING | PRESENT)[feature] in (claim.reason or "")
    assert len(api.run_document(state, run.id).questions) >= len(undecided)


# ---- The page. ----


class _Page(HTMLParser):
    """The page's tags, and the text a reader sees."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.text = ""
        self._hidden = False
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        self._hidden = tag in ("script", "style")

    def handle_endtag(self, tag: str) -> None:
        self._hidden = False

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.text += data


def _analyzed(path: Path) -> tuple[api.Adapters, UUID]:
    state = api.in_memory()
    source = api.add_source(state, name="shop", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(state, source, None)
    return state, api.analyze(state, source, None, trace_id="a" * 32).id


def test_no_value_score_or_note_reaches_the_page(tmp_path: Path) -> None:
    source = tmp_path / "secret-folder.db"
    customers = [
        (700_001 + i, f"person{i}@secret.test", "1961-04-01", "only-value", 81_234.5 + i)
        for i in range(40)
    ]
    # Two customers that are not there, for orphaned values.
    orders = [(800_001 + i, 700_001 + i % 42, f"note-{i}") for i in range(400)]
    with sqlite3.connect(source) as connection:
        connection.execute(
            "CREATE TABLE customer"
            " (customer_id INTEGER, email TEXT, born DATE, kind TEXT, debt REAL)"
        )
        connection.execute("CREATE TABLE orders (order_id INTEGER, customer_id INTEGER, note TEXT)")
        connection.executemany("INSERT INTO customer VALUES (?, ?, ?, ?, ?)", customers)
        connection.executemany("INSERT INTO orders VALUES (?, ?, ?)", orders)
    connection.close()
    state, run_id = _analyzed(source)
    report = api.build_report(state, run_id)
    assert any(c.kind == "relationship" for c in report.claims)
    for claim in report.claims[:2]:
        api.record_verdict(state, claim.id, "accept", note="asked-person7", decided_by="ana-b")

    path = api.write_document(api.run_document(state, run_id), tmp_path / "out")
    text = path.read_text(encoding="utf-8")
    kept = [v for p in report.profiles for v in (p.min_value, p.max_value)]
    assert "person0@secret.test" in kept
    for value in {*kept, *(v for row in (*customers, *orders) for v in row)}:
        assert str(value) not in text
        if isinstance(value, int | float):
            assert f"{value:,}" not in text
    for private in ("asked-person7", "ana-b", "secret-folder", "sqlite:"):
        assert private not in text
    page = _Page(path)
    assert "Confirmed by a person" in page.text
    for claim in [*report.claims, *report.undecided]:
        assert f"{claim.confidence:.2f}" not in page.text
    assert [p.name for p in path.parent.iterdir()] == ["document.html"]


def test_hostile_names_are_shown_as_text_and_the_page_loads_nothing(tmp_path: Path) -> None:
    source = tmp_path / "hostile.db"
    column = '{{ 7 * 7 }}" onfocus="alert(1)'
    with sqlite3.connect(source) as connection:
        connection.execute(
            f'CREATE TABLE "{HOSTILE}" (id INTEGER, "{column.replace(chr(34), chr(34) * 2)}" TEXT)'
        )
        connection.executemany(
            f'INSERT INTO "{HOSTILE}" VALUES (?, NULL)',  # noqa: S608 - a fixed test name
            [(i,) for i in range(9)],
        )
    connection.close()
    state, run_id = _analyzed(source)
    path = api.write_document(api.run_document(state, run_id), tmp_path)

    assert HOSTILE not in path.read_text(encoding="utf-8")
    page = _Page(path)
    assert f"Is {HOSTILE}.{column} still used?" in page.text
    assert not {t for t, _ in page.tags} & {"img", "iframe", "object", "link", "form"}
    assert not [
        a for _, tag in page.tags for a in tag if a.startswith("on") or a in ("src", "style")
    ]
    ids = [tag["id"] for _, tag in page.tags if "id" in tag]
    assert len(ids) == len(set(ids))
    links = {tag["href"] or "" for _, tag in page.tags if "href" in tag}
    assert {link[0] for link in links} == {"#"}
    assert {link[1:] for link in links} <= set(ids)
    (policy,) = [t["content"] or "" for _, t in page.tags if t.get("http-equiv")]
    nonce = policy.split("'nonce-")[1].split("'")[0]
    assert policy == (
        f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}';"
        " base-uri 'none'; form-action 'none'"
    )
    assert [t.get("nonce") for n, t in page.tags if n in ("script", "style")] == [nonce] * 2


def test_it_says_what_it_was_made_from_and_that_joins_may_be_missing(tmp_path: Path) -> None:
    page = _Page(api.write_document(_document([_join()], failed=2), tmp_path))
    text = " ".join(page.text.split())
    assert "DataFoundry 0.3.0 analyzed shop on 2027-01-01 at 09:30 UTC" in text
    assert f"this file was written on {datetime.now(UTC):%Y-%m-}" in text
    assert "Joins may be missing. On its test databases DataFoundry finds about 8 of 10" in text
    assert "below its own target of 85%" in text
    assert "2 checks also failed" in text
    # Change the page's words when the published recall does.
    scorecard = json.loads(
        (Path(__file__).parents[3] / "reports" / "scorecard.json").read_text(encoding="utf-8")
    )
    (current,) = [e for e in scorecard["entries"] if e["id"] == "sa-main"]
    (recall,) = [
        c for c in current["evaluations"][0]["checks"] if c["name"] == "Relationship recall"
    ]
    assert (round(float(recall["measured"]) * 10), recall["passed"]) == (8, False)
    assert recall["text"].endswith("at least 0.85")


def test_a_failed_run_has_no_document() -> None:
    state = api.in_memory()
    run = api.AnalysisRun.model_construct(id=uuid4(), snapshot_id=uuid4(), status="failed")
    state.runs.add(run, [])
    with pytest.raises(api.CatalogError, match="failed"):
        api.run_document(state, run.id)


def _wide(tables: int = 300) -> Document:
    """Each table points to one of the first thirty, and every third one asks a question."""
    names = [f"main.area_{n % 7}_table_{n:03}" for n in range(tables)]
    columns = {name: ["id", *(f"col_{c}" for c in range(18)), "parent_id"] for name in names}
    columns[f"main.{HOSTILE}"] = ["hostile_column"]
    claims: list[api.Claim] = []
    for n, name in enumerate(names):
        claims.append(_key(name, "id"))
        claims.append(_join("parent_id", child=name, parent=names[n % 30]))
        if not n % 3:
            claims.append(
                _finding("dead_column", "col_1", row_count=9).model_copy(update={"asset": name})
            )
    return _document(claims, tables=columns)


def test_three_hundred_tables_fit_in_a_file_that_can_be_mailed(tmp_path: Path) -> None:
    path = api.write_document(_wide(), tmp_path)
    page = _Page(path)
    assert sum("view" in (t.get("class") or "").split() for _, t in page.tags) == 303
    assert path.stat().st_size < 2_000_000


@pytest.mark.browser
def test_the_page_in_a_browser(tmp_path: Path) -> None:
    url = api.write_document(_wide(), tmp_path).as_uri()
    with sync_playwright() as driver:
        chromium = driver.chromium.launch()
        problems: list[str] = []
        page = chromium.new_page(reduced_motion="reduce")
        page.on("console", lambda m: problems.append(m.text))
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.on("dialog", lambda d: problems.append(d.message))
        page.on("request", lambda r: None if r.url == url else problems.append(r.url))
        page.goto(url)
        shown, listed = page.locator(".view:visible"), page.locator("#names li:visible")
        expect(shown).to_have_id("overview")

        # By keyboard: search for a column, then open the table that has it.
        page.get_by_label("Find a table or column").focus()
        page.keyboard.type("HOSTILE_col")
        expect(page.locator("#count")).to_have_text("1 of 301 found")
        expect(listed).to_contain_text("hostile_column")
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        expect(shown.locator("h2")).to_have_text(HOSTILE)
        expect(shown.locator("h2")).to_be_focused()
        expect(page.locator("#names [aria-current=page]")).to_contain_text(HOSTILE)
        page.go_back()
        expect(shown).to_have_id("overview")

        # A table of that name comes before the tables with such a column.
        page.get_by_label("Find a table or column").fill("table_001")
        expect(listed).to_have_count(1)
        page.locator(".page-nav").get_by_text("Open questions (100)").click()
        expect(shown).to_have_id("questions")
        expect(shown.locator("li")).to_have_count(100)

        page.set_viewport_size({"width": 375, "height": 800})
        page.reload()
        expect(listed).to_have_count(0)  # closed on a phone until it is asked for
        assert page.evaluate("document.documentElement.scrollWidth") == 375
        assert not problems

        plain = chromium.new_context(java_script_enabled=False).new_page()
        plain.goto(url)
        expect(plain.locator(".view:visible")).to_have_count(303)
        expect(plain.get_by_label("Find a table or column")).to_be_hidden()
        chromium.close()


def test_the_document_is_made_from_what_a_verdict_says_now(
    school: tuple[benchmarks.Benchmark, Path],
) -> None:
    state, run_id = _analyzed(school[1])
    before = api.run_document(state, run_id)
    join = next(c for c in api.get_claims(state, run_id) if c.kind == "relationship")
    api.record_verdict(state, join.id, "reject", decided_by="ana")
    assert api.run_document(state, run_id).joins.total() == before.joins.total() - 1
    api.record_verdict(state, join.id, "accept", decided_by="ana")
    assert api.run_document(state, run_id).joins["confirmed"] == 1
