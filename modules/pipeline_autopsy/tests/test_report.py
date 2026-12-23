"""`investigation.json` and the offline page (ticket 209)."""

from pathlib import Path

import pytest

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.simulator import Injection, run_pipeline
from pipeline_autopsy.infrastructure.repositories import _investigation, _investigation_row
from pipeline_autopsy.ingestion.openlineage import dump_event


def _investigated(chinook: api.Chinook, tmp_path: Path) -> tuple[api.Store, api.Investigation]:
    store = api.in_memory()
    late = Injection("late_input", "job:ingest_invoices", 0.75, seed=0)
    for day in range(1, 9):
        path = tmp_path / f"day-{day}.jsonl"
        events = run_pipeline(chinook, day=day, seed=0, injection=late if day == 8 else None)
        path.write_text("".join(dump_event(event) + "\n" for event in events), encoding="utf-8")
        run = api.ingest(store, path, trace_id="a" * 32)
    return store, api.investigate(store, run.id, trace_id="b" * 32)


def test_the_report_holds_the_lineage_and_every_suspect(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    store, found = _investigated(chinook, tmp_path)

    report = api.build_report(store, found.id)

    assert report.investigation == found
    assert report.workflow_run.id == found.workflow_run_id
    ids = [node.id for node in report.nodes]
    assert len(ids) == len(set(ids))
    assert {node.id for node in report.nodes if node.suspect} == {s.node for s in found.suspects}
    assert all(up in ids and down in ids for up, down in report.edges)
    assert all(ids.index(up) < ids.index(down) for up, down in report.edges)  # upstream first
    jobs = [node for node in report.nodes if node.kind == "job"]
    assert len(jobs) == 6
    assert all(node.state == "COMPLETE" for node in jobs)
    with pytest.raises(LookupError):
        api.build_report(store, found.workflow_run_id)


def test_an_investigation_stored_before_commits_were_kept_still_loads(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    store, found = _investigated(chinook, tmp_path)
    row = _investigation_row(found.model_copy(update={"code_commit": "f" * 40}))
    assert _investigation(row).code_commit == "f" * 40
    del row["results"]["code_commit"]

    assert _investigation(row) == found
    _, html_path = api.write_investigation_report(
        api.build_report(store, found.id), tmp_path / "out"
    )
    assert 'Code commit <span class="mono">not recorded</span>' in html_path.read_text("utf-8")


def test_the_page_is_offline_scriptless_and_escapes_text(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    store, found = _investigated(chinook, tmp_path)
    report = api.build_report(store, found.id)
    top = report.counted()[0]
    hostile = top.evidence.observations[0].model_copy(update={"detail": "<script>x</script>"})
    evidence = top.evidence.model_copy(update={"observations": (hostile,)})
    suspects = (top.model_copy(update={"evidence": evidence}), *found.suspects[1:])
    tampered = report.model_copy(
        update={"investigation": found.model_copy(update={"suspects": suspects})}
    )

    json_path, html_path = api.write_investigation_report(tampered, tmp_path / "out")

    assert api.InvestigationReport.model_validate_json(json_path.read_text("utf-8")) == tampered
    html = html_path.read_text("utf-8")
    assert "default-src 'none'" in html
    assert "<script" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html
    assert "<svg" in html
    assert f"#1 {top.node.split(':', 1)[1]}" in html
    assert html.count('<rect class="box') == len(report.nodes)
    assert html.count('<path class="edge"') == len(report.edges)
    # Rebuilt from stored state: writing again gives the same files.
    again = api.write_investigation_report(tampered, tmp_path / "out")
    assert again[1].read_text("utf-8") == html
