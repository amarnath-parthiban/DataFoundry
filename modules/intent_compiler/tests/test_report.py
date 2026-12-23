"""plan.html, plan_run.html and a `report` Step's page (ticket 410): written from the store,
scriptless, every chosen name and value escaped, and no source rows in the run report."""

import json
from importlib.resources import files
from pathlib import Path

import pytest

from intent_compiler import api
from intent_compiler.application.ports import Sources
from intent_compiler.infrastructure.repositories import _run, _run_row

LATE_ORDERS = files("intent_compiler").joinpath("examples/late_orders.yaml").read_text()
HOSTILE = "<script>alert(1)</script>"


def _assert_scriptless(html: str) -> None:
    assert "<script" not in html
    assert "default-src 'none'" in html


def test_plan_lines_number_the_steps_and_say_approval_is_needed(sources: Sources) -> None:
    store = api.in_memory()
    attempt = api.compile_intent(
        store, sources, api.load_yaml(LATE_ORDERS), origin="file", trace_id="t"
    )
    lines = api.plan_lines(attempt)
    assert lines[0] == " 1. orders: read public.orders  -> " + ", ".join(
        c.name
        for c in attempt.plan.steps[0].columns  # type: ignore[union-attr]
    )
    assert any('filter orders where "shipped_date" > "required_date"' in line for line in lines)
    assert lines[-1] == f"Needs approval: datafoundry intent approve {attempt.id}"


def test_reports_are_written_escaped_and_hold_no_rows(sources: Sources, tmp_path: Path) -> None:
    store = api.in_memory()
    intent = api.load_document(
        {
            "source": "northwind",
            "steps": [
                {"name": "o", "op": "read", "table": "public.orders"},
                {"name": "s", "op": "sort", "input": "o", "by": [{"column": "order_id"}]},
                {"name": "r", "op": "report", "input": "s", "title": HOSTILE},
            ],
        }
    )
    attempt = api.compile_intent(
        store, sources, intent, origin="request", request=HOSTILE, trace_id="t"
    )
    api.approve_plan(store, attempt.id, approved_by=HOSTILE, trace_id="t")
    run, outcome = api.run(
        store, sources, attempt.id, password=None, trace_id="t", runs_root=tmp_path / "runs"
    )
    assert outcome.succeeded

    page = (Path(run.run_folder) / "reports" / "r.html").read_text(encoding="utf-8")
    _assert_scriptless(page)
    assert "&lt;script&gt;" in page
    assert "Switzerland" in page  # a reported value, in the report Step's own page

    plan_json, plan_html = api.write_plan_report(api.plan_report(store, attempt.id), tmp_path / "p")
    run_json, run_html, _ = api.write_run_report(api.run_report(store, run.id), tmp_path / "r")
    for path in (plan_html, run_html):
        html = path.read_text(encoding="utf-8")
        _assert_scriptless(html)
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "Switzerland" not in run_json.read_text(encoding="utf-8")
    assert "Switzerland" not in run_html.read_text(encoding="utf-8")
    stored = json.loads(plan_json.read_text(encoding="utf-8"))
    assert stored["attempt"]["plan_hash"] == attempt.plan_hash
    with pytest.raises(FileExistsError):
        api.write_plan_report(api.plan_report(store, attempt.id), tmp_path / "p")


def test_a_published_run_still_loads_and_its_page_says_no_commit_was_recorded(
    tmp_path: Path,
) -> None:
    path = Path(__file__).parents[3] / "reports/intent/v0.2.0/demo/report/plan_run.json"
    old = api.PlanRunReport.model_validate_json(path.read_text("utf-8"))
    row = _run_row(old.run)
    del row["result"]["code_commit"]
    assert _run(row) == old.run
    assert old.run.code_commit is None
    new = old.model_copy(update={"run": old.run.model_copy(update={"code_commit": "f" * 40})})
    assert _run(_run_row(new.run)) == new.run

    for report, shown in ((old, "not recorded"), (new, "f" * 40)):
        _, html_path, _ = api.write_run_report(report, tmp_path / shown[:3])
        assert f'Code commit <span class="mono">{shown}</span>' in html_path.read_text("utf-8")


def test_a_moved_step_is_listed_in_the_lines_and_the_page(sources: Sources, tmp_path: Path) -> None:
    store = api.in_memory()
    on = [{"left": "customer_id", "right": "customer_id"}]
    intent = api.load_document(
        {
            "source": "northwind",
            "steps": [
                {"name": "o", "op": "read", "table": "public.orders"},
                {"name": "c", "op": "read", "table": "public.customers"},
                {"name": "j", "op": "join", "left": "o", "right": "c", "on": on},
                {"name": "f", "op": "filter", "input": "j", "where": "country = 'France'"},
            ],
        }
    )
    attempt = api.compile_intent(store, sources, intent, origin="file", trace_id="t")
    assert "    moved f before j (filter_before_join)" in api.plan_lines(attempt)
    _, html = api.write_plan_report(api.plan_report(store, attempt.id), tmp_path / "p")
    text = html.read_text(encoding="utf-8")
    assert '<span class="mono">f</span> before <span class="mono">j</span>' in text
    assert "(filter before join)" in text


def test_a_refused_plan_reports_its_issues(sources: Sources, tmp_path: Path) -> None:
    store = api.in_memory()
    intent = api.load_document(
        {"source": "northwind", "steps": [{"name": "o", "op": "read", "table": "public.nope"}]}
    )
    attempt = api.compile_intent(store, sources, intent, origin="file", trace_id="t")
    _, html = api.write_plan_report(api.plan_report(store, attempt.id), tmp_path / "p")
    text = html.read_text(encoding="utf-8")
    assert "The Intent was refused" in text
    assert "unknown_table" in text
    assert api.plan_lines(attempt)[0].startswith("Refused: [unknown_table]")
