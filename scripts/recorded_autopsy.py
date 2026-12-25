"""Score Pipeline Autopsy on events recorded from a real Airflow (roadmap item S4.1).

    uv run python scripts/recorded_autopsy.py [--out <folder>]

It reads the recording in the module's test fixtures (made by scripts/airflow_recording), compares
each control and each faulty run with the seven healthy ones, and prints which fault was found and
which failure classes had nothing to compare. With `--out` it writes the same as `recorded.json`.
Recorded results are never pooled with the simulated ones, and no pass bar applies to them.
"""

import argparse
import gzip
import json
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from datafoundry_cli.code_commit import code_commit
from pipeline_autopsy import api
from pipeline_autopsy.anomaly_detection.detectors import blind_detectors
from pipeline_autopsy.root_cause.ranking import ALGORITHM_VERSION, above, rank

RECORDING = (
    Path(__file__).parents[1] / "modules/pipeline_autopsy/tests/fixtures/airflow-3.4.1-recording"
)


def load(folder: Path = RECORDING) -> tuple[dict[str, Any], dict[str, api.WorkflowRun]]:
    """The ground truth, and each recorded run by its name there."""
    truth = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as scratch:
        events = Path(scratch) / "events.jsonl"
        events.write_bytes(gzip.decompress((folder / "events.jsonl.gz").read_bytes()))
        paths = api.split_by_workflow_run(events, Path(scratch) / "runs")
        found = {str(run.run_id): run for _, run in map(api.read_workflow_run, paths)}
    return truth, {run["run"]: found[run["openlineage_run_id"]] for run in truth["runs"]}


def score(truth: dict[str, Any], runs: dict[str, api.WorkflowRun]) -> list[dict[str, Any]]:
    config = api.InvestigationConfig()
    healthy = [runs[r["run"]] for r in truth["runs"] if r["role"] == "healthy"]
    results = []
    for recorded in truth["runs"]:
        if recorded["role"] == "healthy":
            continue
        run = runs[recorded["run"]]
        counted = above(rank(run, healthy, config), config)
        blind = blind_detectors(run, healthy, config)
        fault = recorded["fault"]
        nodes = [suspect.node for suspect in counted]
        results.append(
            {
                "run": recorded["run"],
                "role": recorded["role"],
                "state": run.state,
                "fault": fault,
                "could_be_judged": None if fault is None else fault["failure_class"] not in blind,
                "position": nodes.index(fault["node"]) + 1
                if fault and fault["node"] in nodes
                else None,
                "top_node": counted[0].node if counted else None,
                "top_class": counted[0].failure_class if counted else None,
                "blind": list(blind),
            }
        )
    return results


def _line(result: dict[str, Any]) -> str:
    fault = result["fault"]
    what = "control" if fault is None else f"{fault['failure_class']} {fault['magnitude']}"
    judged = "" if fault is None else "  judged" if result["could_be_judged"] else "  blind"
    top = f"{result['top_node']} ({result['top_class']})" if result["top_node"] else "no anomaly"
    return f"{result['run']}  {what:<26}{judged:<9}  {result['state']:<9} {top}"


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path)
    out: Path | None = parser.parse_args(argv).out
    truth, runs = load()
    results = score(truth, runs)
    print("\n".join(map(_line, results)))
    faults = [r for r in results if r["fault"]]
    controls = [r for r in results if not r["fault"]]
    summary = {
        "faults": len(faults),
        "could_be_judged": sum(r["could_be_judged"] for r in faults),
        "ranked_first": sum(r["position"] == 1 for r in faults),
        "controls": len(controls),
        "controls_flagged": sum(r["top_node"] is not None for r in controls),
    }
    print(summary)
    if out is not None:
        out.mkdir(parents=True)  # never overwrite a result
        report = {
            "schema_version": 1,
            "evidence": "recorded",
            "airflow": truth["airflow"],
            "algorithm_version": ALGORITHM_VERSION,
            "code_commit": code_commit(),
            "healthy_runs": sum(r["role"] == "healthy" for r in truth["runs"]),
            "summary": summary,
            "results": results,
        }
        (out / "recorded.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
        )


if __name__ == "__main__":
    main()
