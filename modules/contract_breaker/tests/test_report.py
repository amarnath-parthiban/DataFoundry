"""A ContractRun's report: contract_run.json and the offline page (ticket 309, ADR 0012)."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from contract_breaker import api
from contract_breaker.application.run import local_settings

HOSTILE = "<script>alert(1)</script>"  # a service under test chooses its paths and messages


def _violation(check: str, replays_failed: int | None, body: bytes) -> api.Violation:
    request = api.RecordedRequest(
        method="GET",
        url=f"http://127.0.0.1:9000/books?q={HOSTILE}",
        headers={"Authorization": "[Filtered]", "Accept": "application/json"},
        body=body,
    )
    return api.Violation(
        check=check,
        code="ST101",
        method="GET",
        path="/books",
        message=f"Server error {HOSTILE}",
        reproduction=(request,),
        response=api.ResponseSummary(status_code=500, content_type="text/html"),
        engine_replay='{"case_id": "a"}',
        replays_failed=replays_failed,
    )


def _stored(runs: api.ContractRunRepository) -> api.ContractRun:
    run = api.ContractRun(
        id=uuid4(),
        trace_id="t" * 32,
        started_at=datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
        spec="openapi.json",
        contract_sha256="a" * 64,
        target="local",
        base_url="http://127.0.0.1:9000",
        defects=(),
        settings=local_settings(seed=3, auth_header_env="MY_TOKEN", filtered_headers=("X-Key",)),
        engine_version="4.35.0",
        cut_short=True,
        requests=12,
        elapsed_s=0.5,
        violations=(
            _violation("not_a_server_error", 3, b'{"title": "\xc3\xa9"}'),
            _violation("status_code_conformance", 1, b"\xff\xfe"),  # not text
            _violation("response_schema_conformance", None, b""),
        ),
    )
    runs.add(run, '{"openapi": "3.1.0", "paths": {}}')
    return run


def test_the_engines_reports_are_written_as_files_of_their_own(tmp_path: Path) -> None:
    runs = api.in_memory()
    stored = _stored(runs)
    run = stored.model_copy(
        update={"id": uuid4(), "reports": {"pytest": "def test():\r\n    pass\n", "junit": "<x/>"}}
    )
    runs.add(run, '{"openapi": "3.1.0", "paths": {}}')

    paths = api.write_run_report(api.build_report(runs, run.id), tmp_path)

    assert [path.name for path in paths] == [
        "contract_run.json",
        "contract_run.html",
        "junit.xml",
        "test_contract_run.py",
    ]
    assert paths[3].read_bytes() == b"def test():\r\n    pass\n"  # as the engine wrote it
    assert "reports" not in json.loads(paths[0].read_text("utf-8"))["run"]
    assert len(api.write_run_report(api.build_report(runs, stored.id), tmp_path / "b")) == 2


def test_the_json_holds_the_run_and_each_violations_id(tmp_path: Path) -> None:
    runs = api.in_memory()
    run = _stored(runs)

    json_path, *_ = api.write_run_report(api.build_report(runs, run.id), tmp_path)

    written = json.loads(json_path.read_text("utf-8"))
    assert written["schema_version"] == 1
    assert written["violation_ids"] == [str(api.violation_id(run.id, v)) for v in run.violations]
    assert all("engine_replay" not in v for v in written["run"]["violations"])
    report = api.ContractRunReport.model_validate_json(json_path.read_text("utf-8"))
    assert report.run.violations[0].reproduction == run.violations[0].reproduction


def test_a_published_run_still_loads_and_its_page_says_no_commit_was_recorded(
    tmp_path: Path,
) -> None:
    path = Path(__file__).parents[3] / "reports/contract/v0.1.0/demo/contract_run.json"
    old = api.ContractRunReport.model_validate_json(path.read_text("utf-8"))
    assert old.run.code_commit is None
    new = old.model_copy(update={"run": old.run.model_copy(update={"code_commit": "f" * 40})})

    for report, shown in ((old, "not recorded"), (new, "f" * 40)):
        _, html_path, *_ = api.write_run_report(report, tmp_path / shown[:3])
        assert f'Code commit <span class="mono">{shown}</span>' in html_path.read_text("utf-8")


def test_the_page_is_offline_scriptless_and_escapes_text(tmp_path: Path) -> None:
    runs = api.in_memory()
    run = _stored(runs)
    report = api.build_report(runs, run.id)

    _, html_path, *_ = api.write_run_report(report, tmp_path)

    html = html_path.read_text("utf-8")
    assert "default-src 'none'" in html
    assert "<script" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    links = set(re.findall(r'href="([^"]*)"', html))
    assert all(link.startswith("#") or link == "contract_run.json" for link in links)
    for id_ in report.violation_ids:
        assert f'href="#v-{id_}"' in html
        assert f"datafoundry contract replay {id_}" in html
    assert "reproduced 3/3<" in html
    assert "reproduced 1/3, flaky" in html
    assert "not replayable" in html
    assert "é" in html  # a UTF-8 body is shown as text
    assert "2 bytes, not UTF-8 text" in html
    assert "A budget stopped the run" in html
    assert "MY_TOKEN" in html  # the variable's name, never its value
    assert "authorization, cookie, proxy-authorization, set-cookie, X-Key</dd>" in html
    again = api.write_run_report(report, tmp_path)
    assert again[1].read_text("utf-8") == html  # rebuilt from the store: the same page


def test_the_latest_verdict_on_each_violation_counts(tmp_path: Path) -> None:
    runs = api.in_memory()
    run = _stored(runs)
    first, second, _ = (api.violation_id(run.id, v) for v in run.violations)

    api.record_verdict(runs, first, "accept", decided_by="ana", note=f"Bad {HOSTILE}")
    latest = api.record_verdict(runs, first, "reject", decided_by="ben", note="The spec is wrong")
    api.record_verdict(runs, second, "accept", decided_by="ana")
    report = api.build_report(runs, run.id)
    json_path, html_path, *_ = api.write_run_report(report, tmp_path)

    assert report.verdicts[first] == latest
    assert [verdict for _, _, verdict in report.violations()][2] is None
    written = json.loads(json_path.read_text("utf-8"))
    assert written["verdicts"][str(first)]["decision"] == "reject"
    html = html_path.read_text("utf-8")
    assert "Rejected: the Contract or the check is wrong, by ben" in html
    assert "The spec is wrong" in html
    assert "Bad &lt;script" not in html  # only the latest Verdict's note is shown
    assert html.count("<td>defect</td>") == 1
    assert html.count("<td>none yet</td>") == 1
    assert f"datafoundry contract verdict {api.violation_id(run.id, run.violations[2])}" in html


def test_the_page_lists_the_earlier_requests_a_violation_needs(tmp_path: Path) -> None:
    runs = api.in_memory()
    stored = _stored(runs)
    first, second, _ = stored.violations
    run = stored.model_copy(
        update={
            "id": uuid4(),
            "violations": (first.model_copy(update={"shortest_history": (2,)}), second),
        }
    )
    journal = [
        api.JournalEntry(
            sent_by="engine",
            request=api.RecordedRequest(
                method="POST", url=f"http://127.0.0.1:9000/{name}", headers={}, body=None
            ),
            status_code=201,
            response_sha256="a" * 64,
        )
        for name in ("unneeded", f"needed{HOSTILE}")
    ]
    runs.add(run, '{"openapi": "3.1.0", "paths": {}}', journal)

    report = api.build_report(runs, run.id)
    json_path, html_path, *_ = api.write_run_report(report, tmp_path)

    assert report.histories == {api.violation_id(run.id, first): (journal[1].request,)}
    assert api.ContractRunReport.model_validate_json(json_path.read_text("utf-8")).histories
    page = html_path.read_text("utf-8")
    assert page.count("only after 1 earlier request of the run, sent first in this order") == 1
    assert "POST http://127.0.0.1:9000/needed&lt;script&gt;" in page
    assert "unneeded" not in page


def test_a_verdict_needs_a_stored_violation() -> None:
    with pytest.raises(LookupError, match="No Violation"):
        api.record_verdict(api.in_memory(), uuid4(), "accept", decided_by="ana")


def test_an_unknown_run_has_no_report() -> None:
    with pytest.raises(LookupError, match="No ContractRun"):
        api.build_report(api.in_memory(), uuid4())
