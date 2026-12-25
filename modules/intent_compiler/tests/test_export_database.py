"""An export to a new DuckDB or SQLite file (ticket 414, issue #184)."""

import json
import sqlite3
from collections.abc import Sequence
from decimal import Decimal
from importlib.resources import files
from pathlib import Path

import duckdb
import pytest

from ai import ModelReply, Prompt
from intent_compiler import api
from intent_compiler.application.ports import Sources
from intent_compiler.application.request import compile_request
from intent_compiler.compiler.plan import Plan, compile_plan
from intent_compiler.ir.model import intent_hash
from intent_compiler.parser.written_form import load_document, load_yaml
from intent_compiler.runtime.outcome import Limits, Outcome, Source
from intent_compiler.runtime.runner import _write_database, run_plan
from intent_compiler.validation.catalog import Catalog
from intent_compiler.validation.passes import check

KINDS = ("duckdb", "sqlite")
ORDERS: dict[str, object] = {"name": "o", "op": "read", "table": "public.orders"}
# `src`, `data` and `export_database` are names the runner itself uses in DuckDB.
DETAILS: list[dict[str, object]] = [
    {"name": "data", "op": "read", "table": "public.order_details"},
    {
        "name": "export_database",
        "op": "aggregate",
        "input": "data",
        "group_by": ["product_id"],
        "measures": [
            {"name": "units", "function": "sum", "column": "quantity"},
            {"name": "discounts", "function": "sum", "column": "discount"},
        ],
    },
    {
        "name": "src",
        "op": "rename",
        "input": "export_database",
        "columns": {"product_id": "select"},
    },
]
TOTALS = [(11, 21, "0.05"), (42, 50, "0.25"), (72, 5, "0.15")]


def _page(_: str, __: Sequence[str], ___: Sequence[tuple[object, ...]], ____: int) -> str:
    return "page"


def _plan(catalog: Catalog, *steps: dict[str, object]) -> Plan:
    intent = load_document({"source": "northwind", "steps": list(steps)})
    return compile_plan(check(intent, catalog, "file"))


def _export(of: str, kind: str, folder: str = "saved") -> dict[str, object]:
    return {"name": f"to_{folder}", "op": "export", "input": of, "folder": folder, "format": kind}


def _run(plan: Plan, database: Path, tmp_path: Path, run: str = "run", **limits: object) -> Outcome:
    return run_plan(
        plan,
        Source(kind="duckdb", url=f"duckdb:///{database.as_posix()}", password=None),
        tmp_path / run,
        out=tmp_path / "out",
        limits=Limits(**limits),  # type: ignore[arg-type]
        render_report=_page,
    )


@pytest.mark.parametrize("kind", KINDS)
def test_an_export_database_holds_the_rows_in_one_table(
    kind: str, catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    before = northwind_file.read_bytes()
    plan = _plan(catalog, *DETAILS, _export("src", kind))
    assert plan.approval_needed
    outcome = _run(plan, northwind_file, tmp_path)
    assert outcome.succeeded, outcome.message
    assert outcome.exports == (tmp_path / "out" / "saved",)
    # The file alone: no write-ahead log or journal beside it.
    assert [p.name for p in (tmp_path / "out" / "saved").iterdir()] == [f"data.{kind}"]
    file = tmp_path / "out" / "saved" / f"data.{kind}"
    query = 'SELECT "select", units, discounts FROM data ORDER BY 1'
    if kind == "duckdb":
        with duckdb.connect(str(file), read_only=True) as connection:
            rows = connection.execute(query).fetchall()
            tables = connection.execute("SELECT table_name FROM duckdb_tables()").fetchall()
        assert rows == [(key, units, Decimal(total)) for key, units, total in TOTALS]
    else:
        lite = sqlite3.connect(file)
        rows = lite.execute(query).fetchall()
        tables = lite.execute("SELECT name FROM sqlite_master").fetchall()
        lite.close()
        assert rows == TOTALS  # whole numbers stay numbers; a decimal is exact, as text
    assert tables == [("data",)]
    assert northwind_file.read_bytes() == before


def test_sqlite_keeps_numbers_as_numbers_and_the_rest_as_the_docs_say(tmp_path: Path) -> None:
    folder = tmp_path / "it's"  # a quote in the path
    folder.mkdir()
    sql = """SELECT 10::UBIGINT AS a, 9::HUGEINT AS b, 7::SMALLINT AS c, 0.1::DOUBLE AS d,
        1.10::DECIMAL(4, 2) AS e, DATE '2024-02-29' AS f, true AS g, 'nan'::DOUBLE AS h,
        'x' AS "i""j\""""
    with duckdb.connect(":memory:") as connection:
        _write_database(connection, sql, "sqlite", folder)
    lite = sqlite3.connect(folder / "data.sqlite")
    cursor = lite.execute("SELECT * FROM data")
    names = [column[0] for column in cursor.description]
    rows = cursor.fetchall()
    lite.close()
    assert names == [*"abcdefgh", 'i"j']
    assert rows == [(10, 9, 7, 0.1, "1.10", "2024-02-29", 1, None, "x")]


@pytest.mark.parametrize("kind", KINDS)
def test_a_run_that_fails_leaves_no_database_behind(
    kind: str, catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    plan = _plan(
        catalog,
        ORDERS,
        {"name": "one", "op": "read", "table": "public.customers"},
        _export("one", kind, "small"),
        _export("o", kind, "big"),
    )
    outcome = _run(plan, northwind_file, tmp_path, max_rows=3)
    assert (outcome.failed_step, outcome.failure_class) == ("to_big", "row_limit")
    assert list((tmp_path / "out").iterdir()) == []


def test_a_total_too_large_for_sqlite_fails_the_run_and_leaves_nothing(
    catalog: Catalog, tmp_path: Path
) -> None:
    database = tmp_path / "large.duckdb"
    with duckdb.connect(str(database)) as connection:
        connection.execute(
            "CREATE SCHEMA public; CREATE TABLE public.order_details AS SELECT"
            " 1::SMALLINT AS order_id, 1::SMALLINT AS product_id, 1::REAL AS unit_price,"
            " 9223372036854775807::BIGINT AS quantity, 0::DECIMAL(4, 2) AS discount FROM range(2)"
        )
    failed = _run(_plan(catalog, *DETAILS, _export("src", "sqlite")), database, tmp_path, "a")
    assert (failed.failed_step, failed.failure_class) == ("to_saved", "engine_error")
    assert list((tmp_path / "out").iterdir()) == []
    kept = _run(_plan(catalog, *DETAILS, _export("src", "duckdb")), database, tmp_path, "b")
    assert kept.succeeded, kept.message


@pytest.mark.parametrize("kind", KINDS)
def test_a_folder_made_since_the_check_is_kept_and_nothing_is_published(
    kind: str, catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    saved = tmp_path / "out" / "saved"
    saved.mkdir(parents=True)
    (saved / f"data.{kind}").write_text("someone else's")
    # `first` is renamed into place before `saved` turns out to be taken.
    plan = _plan(catalog, ORDERS, _export("o", kind, "first"), _export("o", kind))
    outcome = _run(plan, northwind_file, tmp_path)
    assert (outcome.succeeded, outcome.failure_class) == (False, "engine_error")
    assert outcome.exports == ()
    assert (saved / f"data.{kind}").read_text() == "someone else's"
    assert list((tmp_path / "out").iterdir()) == [saved]


def test_an_approval_covers_one_target(sources: Sources, tmp_path: Path) -> None:
    """The folder and the format are in the Plan's hash, so another target is another Plan."""
    store = api.in_memory()

    def compiled(kind: str, folder: str) -> api.PlanAttempt:
        steps = [ORDERS, _export("o", kind, folder)]
        intent = load_document({"source": "northwind", "steps": steps})
        return api.compile_intent(store, sources, intent, origin="file", trace_id="t")

    first = compiled("duckdb", "saved")
    api.approve_plan(store, first.id, approved_by="ana", trace_id="t")
    others = [compiled("sqlite", "saved"), compiled("duckdb", "elsewhere")]
    assert len({first.plan_hash, *(other.plan_hash for other in others)}) == 3
    for other in others:
        with pytest.raises(api.IntentRefusedError, match="approval_missing"):
            api.run(
                store,
                sources,
                other.id,
                password=None,
                out=tmp_path / "out",
                runs_root=tmp_path / "runs",
                trace_id="t",
                render_report=_page,
            )
    assert not (tmp_path / "out").exists()


class _Model:
    model = "fake"
    digest = "d" * 64
    temperature = 0.0

    def __init__(self, text: str) -> None:
        self.text = text
        self.prompt: Prompt | None = None

    def answer(self, prompt: Prompt) -> ModelReply:
        self.prompt = prompt
        return ModelReply(self.text, self.model, self.digest, 1, 1, 1)


@pytest.mark.parametrize("kind", KINDS)
def test_a_model_is_not_offered_a_database_and_cannot_ask_for_one(
    kind: str, sources: Sources
) -> None:
    steps = [ORDERS, _export("o", kind)]
    answer = {"answer": "intent", "intent": {"source": "northwind", "steps": steps}}
    model = _Model(json.dumps(answer))
    store = api.in_memory()
    found = compile_request(
        store, sources, model, "Save the orders", source="northwind", trace_id="t"
    )
    assert (found.miss, found.attempt) == ("invalid_ir", None)
    assert [issue.code for issue in found.issues] == ["database_from_request"]
    assert model.prompt is not None
    offered = json.dumps(model.prompt.schema()) + model.prompt.system
    assert "duckdb" not in offered.lower()
    assert "sqlite" not in offered.lower()


def test_an_intent_hashes_as_it_did_before_export_databases() -> None:
    text = files("intent_compiler").joinpath("examples/late_orders.yaml").read_text()
    assert intent_hash(load_yaml(text)) == (
        "8697d4f1074a342d28a20ac93654d66696c80dcd9d36ba6f83b5714f293cc8c9"
    )
