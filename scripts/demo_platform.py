"""One run through the modules that hand work to each other, on Chinook.

Every connection below is implemented. The first two arrows are Python calls through
`schema_archaeologist.api`; the last is a file one module writes and the next one reads.

1. Schema Archaeologist analyzes Chinook with its declared keys removed, using the model that
   never trained on it.
2. Data Mirage reads that run's SchemaGraph and writes a synthetic copy.
3. Schema Archaeologist analyzes the copy, stripped of its keys too. The Relationships it finds
   are the ones the synthetic rows still carry.
4. Intent Compiler compiles a written Intent against the copy and checks its join against the
   copy's SchemaGraph. It warns that the joined column is no accepted Key; a person's Verdict on
   that Key clears the warning. The approved Plan then runs five times. A second Intent, whose join
   follows no Relationship, is compiled too, to show that warning.
5. A bad row is added to the copy, a file this script made, and the Plan runs once more. Its
   `check` Step stops it.
6. Pipeline Autopsy ingests the six PlanRuns' OpenLineage events and ranks the Steps of the last.

ContractBreaker is not here: it imports no other module and none imports it (ticket 306). Its own
worked example is `scripts/demo_contractbreaker.py`.

    uv run python scripts/demo_platform.py <out> [--seed N]

Needs no app database and no LLM. Downloads Chinook on first use. Writes into <out> (refused if it
exists): `walkthrough.json`, which the website draws, and each stage's own report beside it.
Exits 1 when a stage does not do what is written above.
"""

import argparse
import json
import sqlite3
import sys
import tempfile
import uuid
from contextlib import closing
from importlib.resources import files
from pathlib import Path
from typing import Any

from local_paths import strip_local_paths

from data_mirage import api as mirage
from datafoundry_cli.code_commit import code_commit
from intent_compiler import api as intent
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api as sa
from schema_archaeologist.evaluation.strip import strip_sqlite

SOURCE = "chinook"
COPY = "chinook_synthetic"
HEALTHY_RUNS = 5  # the fewest Pipeline Autopsy compares with

INTENT = f"""\
schema_version: 1
source: {COPY}
steps:
  - name: invoices
    op: read
    table: main.Invoice
  - name: positive
    op: check
    input: invoices
    rule: range
    column: Total
    min: 0
  - name: customers
    op: read
    table: main.Customer
  - name: sales
    op: join
    left: positive
    right: customers
    how: inner
    on:
      - {{left: CustomerId, right: CustomerId}}
  - name: by_country
    op: aggregate
    input: sales
    group_by: [Country]
    measures:
      - {{name: revenue, function: sum, column: Total}}
  - name: ranked
    op: sort
    input: by_country
    by:
      - {{column: revenue, descending: true}}
"""

# A plausible slip: an invoice's customer matched to the employee with the same number.
WRONG_JOIN = INTENT.replace("main.Customer", "main.Employee").replace(
    "right: CustomerId", "right: EmployeeId"
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    out: Path = args.out
    if out.exists():
        print(f"{out} already exists; the demo never overwrites.", file=sys.stderr)
        return 2
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        story = walk(out, Path(work), args.seed)
    (out / "walkthrough.json").write_text(
        json.dumps(story, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    strip_local_paths(out)
    print(json.dumps(story, indent=2, ensure_ascii=False))
    return 0 if _holds(story) else 1


def walk(out: Path, work: Path, seed: int) -> dict[str, Any]:
    trace_id = uuid.uuid4().hex
    shipped = Path(str(files("schema_archaeologist") / "scoring_models"))
    version = sa.load_model()[0].version
    fold, sha256 = sa.load_model(shipped / f"sa-model-{version}-without-{SOURCE}.json")
    config = sa.RunConfig(model=fold, model_sha256=sha256)
    adapters = sa.in_memory()

    stripped = sa.prepare_benchmark(sa.load_benchmark(SOURCE))
    run_id, understood = _analyze(adapters, SOURCE, stripped, config, trace_id, out / "source")

    generation = mirage.generate(
        adapters,
        run_id,
        datasets=mirage.in_memory(),
        password_of=lambda _: None,
        trace_id=trace_id,
        code_commit=code_commit(),
        seed=seed,
        out=work / "copy.sqlite",
    )
    dataset = generation.dataset
    mirage.write_json_report(dataset, out / "dataset")
    mirage.write_html_report(dataset, out / "dataset")

    copy = work / "copy-stripped.sqlite"
    strip_sqlite(Path(generation.target), copy)
    copy_run_id, recovered = _analyze(adapters, COPY, copy, config, trace_id, out / "copy")

    store = intent.in_memory()
    sources = intent.SchemaArchaeologistSources(adapters)

    def compiled(written: str) -> intent.PlanAttempt:
        document = intent.load_yaml(written)
        return intent.compile_intent(store, sources, document, origin="file", trace_id=trace_id)

    unreviewed = _warnings(compiled(INTENT))
    (customer_key,) = (
        claim.id
        for claim in sa.get_claims(adapters, copy_run_id)
        if claim.kind == "key" and claim.asset == "main.Customer"
    )
    sa.record_verdict(adapters, customer_key, "accept", decided_by="demo")
    wrong_join = _warnings(compiled(WRONG_JOIN))
    attempt = compiled(INTENT)
    if attempt.plan is None:
        raise SystemExit("\n".join(issue.describe() for issue in attempt.issues))
    intent.approve_plan(store, attempt.id, approved_by="demo", trace_id=trace_id)
    intent.write_plan_report(intent.plan_report(store, attempt.id), out / "plan")

    workflow = autopsy.in_memory()
    runs: list[dict[str, Any]] = []
    first_rows: list[list[str]] = []
    for number in range(HEALTHY_RUNS + 1):
        if number == HEALTHY_RUNS:
            with closing(sqlite3.connect(copy)) as connection, connection:
                connection.execute(
                    "UPDATE Invoice SET Total = -1 WHERE rowid = (SELECT min(rowid) FROM Invoice)"
                )
        plan_run, outcome = intent.run(
            store,
            sources,
            attempt.id,
            password=None,
            trace_id=trace_id,
            code_commit=code_commit(),
            runs_root=work / "runs",
        )
        if number == 0:
            first_rows = [[str(value) for value in row] for row in outcome.preview[:5]]
        # The healthy runs' reports only feed the ingest; the failed one's is kept.
        folder = out / "plan-run" if number == HEALTHY_RUNS else work / f"report-{number}"
        intent.write_run_report(intent.run_report(store, plan_run.id), folder)
        ingested = autopsy.ingest(workflow, folder / "openlineage.jsonl", trace_id=trace_id)
        runs.append(
            {
                "succeeded": outcome.succeeded,
                "failed_step": plan_run.failed_step,
                "failure_class": plan_run.failure_class,
                "events": ingested.event_count,
            }
        )
    investigation = autopsy.investigate(
        workflow, ingested.id, trace_id=trace_id, code_commit=code_commit()
    )
    autopsy.write_investigation_report(
        autopsy.build_report(workflow, investigation.id), out / "investigation"
    )

    assert dataset.fidelity is not None
    scores = sorted(column.score for column in dataset.fidelity.columns)
    return {
        "schema_version": 1,
        "code_commit": code_commit(),
        "trace_id": trace_id,
        "seed": seed,
        "source": understood,
        "copy": {
            "generator": dataset.config.generator,
            "tables": len(dataset.tables),
            "rows": sum(table.rows for table in dataset.tables),
            "integrity_violations": sum(check.violations for check in dataset.checks),
            "median_column_fidelity": scores[len(scores) // 2],
        },
        "recovered": {
            **recovered,
            "kept": len(_links(understood) & _links(recovered)),
            "lost": sorted(_links(understood) - _links(recovered)),
            "gained": sorted(_links(recovered) - _links(understood)),
        },
        "intent": {
            "written": INTENT,
            "plan_hash": attempt.plan_hash,
            "steps": [
                {"name": step.name, "op": step.op, "sql": step.sql} for step in attempt.plan.steps
            ],
            "warnings_before_verdict": unreviewed,
            "warnings": _warnings(attempt),
            "wrong_join_warnings": wrong_join,
            "result_columns": ["Country", "revenue"],
            "first_rows": first_rows,
        },
        "runs": runs,
        "investigation": {
            "compared_with": len(investigation.healthy_run_ids),
            "suspects": [
                {
                    "rank": suspect.rank,
                    "node": suspect.node,
                    "failure_class": suspect.failure_class,
                    "score": suspect.score,
                }
                for suspect in investigation.suspects
            ],
        },
    }


def _analyze(
    adapters: sa.Adapters,
    name: str,
    database: Path,
    config: sa.RunConfig,
    trace_id: str,
    directory: Path,
) -> tuple[uuid.UUID, dict[str, Any]]:
    source = sa.add_source(adapters, name=name, url=f"sqlite:///{database.as_posix()}")
    sa.take_snapshot(adapters, source, None)
    run = sa.analyze(
        adapters, source, None, trace_id=trace_id, code_commit=code_commit(), config=config
    )
    # The page of a whole run is over half a megabyte, so the site links the JSON.
    sa.write_json_report(sa.build_report(adapters, run.id), directory)
    claims = sa.get_claims(adapters, run.id)
    return run.id, {
        "keys": sum(claim.kind == "key" for claim in claims),
        "relationships": [
            {
                "from": f"{claim.dependent_asset} ({', '.join(claim.dependent_columns)})",
                "to": f"{claim.referenced_asset} ({', '.join(claim.referenced_columns)})",
                "confidence": round(claim.confidence, 4),
            }
            for claim in claims
            if claim.kind == "relationship"
        ],
    }


def _warnings(attempt: intent.PlanAttempt) -> list[str]:
    return [warning.describe() for warning in attempt.plan.warnings] if attempt.plan else []


def _links(analysis: dict[str, Any]) -> set[str]:
    return {f"{link['from']} -> {link['to']}" for link in analysis["relationships"]}


def _holds(story: dict[str, Any]) -> bool:
    """Whether each stage did what the docstring says."""
    *healthy, failed = story["runs"]
    suspects = story["investigation"]["suspects"]
    checks = {
        "the copy has integrity violations": story["copy"]["integrity_violations"] == 0,
        "the Verdict cleared no warning": bool(story["intent"]["warnings_before_verdict"])
        and not story["intent"]["warnings"],
        "the wrong join is not warned about": any(
            "join_not_in_graph" in warning for warning in story["intent"]["wrong_join_warnings"]
        ),
        "a healthy run failed": all(run["succeeded"] for run in healthy),
        "the bad row did not stop the run": failed["failed_step"] == "positive",
        "the check Step is not the top Suspect": suspects[0]["node"].endswith("positive"),
    }
    for problem, fine in checks.items():
        if not fine:
            print(f"The walkthrough does not hold: {problem}.", file=sys.stderr)
    return all(checks.values())


if __name__ == "__main__":
    sys.exit(main())
