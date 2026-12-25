"""Events recorded from a real Airflow 3.4.1 (roadmap item S4.1): they reconstruct, and they show
which failure classes such events let the detectors judge. `scripts/recorded_autopsy.py` reports
the same recording."""

import gzip
import json
from pathlib import Path

from pipeline_autopsy import api
from pipeline_autopsy.anomaly_detection.detectors import blind_detectors
from pipeline_autopsy.root_cause.ranking import above, rank

RECORDING = Path(__file__).parent / "fixtures" / "airflow-3.4.1-recording"
CONFIG = api.InvestigationConfig()


def test_a_real_airflow_shows_late_and_failed_jobs_and_nothing_about_the_data(
    tmp_path: Path,
) -> None:
    events = tmp_path / "events.jsonl"
    events.write_bytes(gzip.decompress((RECORDING / "events.jsonl.gz").read_bytes()))
    paths = api.split_by_workflow_run(events, tmp_path / "runs")
    runs = {str(run.run_id): run for _, run in map(api.read_workflow_run, paths)}
    truth = json.loads((RECORDING / "truth.json").read_text("utf-8"))["runs"]
    assert set(runs) == {recorded["openlineage_run_id"] for recorded in truth}
    healthy = [runs[r["openlineage_run_id"]] for r in truth if r["role"] == "healthy"]
    assert len(healthy) == 7

    found = {}
    for recorded in truth:
        run = runs[recorded["openlineage_run_id"]]
        assert run.state == ("COMPLETE" if recorded["airflow_state"] == "success" else "FAIL")
        # Declared inlets and outlets carry no schema and no statistics.
        assert blind_detectors(run, healthy, CONFIG) == (
            "row_count_drop",
            "schema_change",
            "broken_references",
            "null_shift",
        )
        if counted := above(rank(run, healthy, CONFIG), CONFIG):
            fault = recorded["fault"]
            assert (counted[0].node, counted[0].failure_class) == (
                fault["node"],
                fault["failure_class"],
            )
            found[fault["failure_class"], fault["magnitude"]] = counted[0].score

    # The 10-minute delay stays under the threshold: only delays of 15 minutes or more count.
    assert set(found) == {("late_input", "severe"), ("job_error", "mild"), ("job_error", "severe")}
