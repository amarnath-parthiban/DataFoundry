"""Pipeline Autopsy's worked example (ticket 209).

A late input upstream of the fan-in: most of the day's invoice files have not landed when
`ingest_invoices` runs, so the sales join downstream comes out short. The revenue report keeps
one row per country, so its row count does not move: the symptom that shows is the sales join.

1. Simulate the Chinook pipeline: 7 healthy runs, then the failing run (`late-input-invoices`).
2. Ingest all eight WorkflowRuns into an in-memory store.
3. Investigate the failing run, and rank its nodes the "blame the symptom" way too.
4. Write the Investigation's report.

    uv run python scripts/demo_autopsy.py <out> [--seed N] [--magnitude mild|severe|x]

Needs no app database and no LLM. Downloads Chinook on first use. Writes into <out> (refused
if it exists):

    runs/healthy-NN.jsonl, failing.jsonl, truth.json   the simulated OpenLineage events
    report/investigation.json, investigation.html      the Investigation's report

Prints both rankings and the top Suspect's Evidence. Exits 1 when the ranker does not name the
injected node first, or when blaming the symptom names it too (the example would show nothing).
"""

import argparse
import sys
from pathlib import Path

from datafoundry_cli.code_commit import code_commit
from pipeline_autopsy import api
from pipeline_autopsy.evaluation.harness import BASELINES

SCENARIO = "late-input-invoices"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--magnitude", default="severe")
    args = parser.parse_args()
    out: Path = args.out
    if out.exists():
        print(f"{out} already exists; the demo never overwrites.", file=sys.stderr)
        return 2

    truth = api.simulate(SCENARIO, magnitude=args.magnitude, seed=args.seed, out=out / "runs")
    store = api.in_memory()
    for name in truth.healthy_runs:
        api.ingest(store, out / "runs" / name, trace_id="demo")
    failing = api.ingest(store, out / "runs" / truth.failing_run, trace_id="demo")
    found = api.investigate(store, failing.id, trace_id="demo", code_commit=code_commit())
    _, workflow_run = api.get_workflow_run(store, failing.id)
    symptom = BASELINES["blame_symptom"](workflow_run, found.suspects, found.config, args.seed)
    json_path, html_path = api.write_investigation_report(
        api.build_report(store, found.id), out / "report"
    )

    counted = found.counted()
    print(f"Injected: {truth.failure_class} at {truth.node}, magnitude {truth.magnitude}.")
    print(f"Compared with {len(found.healthy_run_ids)} healthy runs.\n")
    print("Blame the symptom (the most downstream anomalous node first):")
    for position, node in enumerate(symptom[:3], start=1):
        print(f"  {position}. {node}")
    print("\nPipeline Autopsy:")
    for suspect in counted[:3]:
        explained = suspect.evidence.explained_by
        print(
            f"  {suspect.rank}. {suspect.node}  {suspect.failure_class}  score {suspect.score:.2f}"
            + (f"  (explained by {', '.join(explained)})" if explained else "")
        )
    if counted:
        print(f"\nEvidence for {counted[0].node}:")
        for observation in counted[0].evidence.observations[:4]:
            if observation.deviation is None:
                measured = observation.detail or "binary detector"
            else:
                measured = (
                    f"{observation.observed:g} against a healthy median of"
                    f" {observation.healthy_median:g} (z {observation.deviation:.1f})"
                )
            print(
                f"  {observation.metric} of {observation.subject}: {measured},"
                f" score {observation.score:.2f}"
            )
        print(f"  cites {len(counted[0].evidence.event_ids)} ExecutionEvents")
    print(f"\n{json_path}\n{html_path}")

    ranker_right = bool(counted) and counted[0].node == truth.node
    symptom_right = bool(symptom) and symptom[0] == truth.node
    if not ranker_right or symptom_right:
        print(
            "\nThe example does not hold: "
            + ("the ranker missed the injected node." if not ranker_right else "")
            + (" Blaming the symptom found it too." if symptom_right else ""),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
