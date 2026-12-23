"""Intent Compiler's worked example (ticket 410).

1. Register Northwind through Schema Archaeologist's `api` and take its snapshot.
2. Compile the shipped `late_orders.yaml` into a Plan, print it and write `plan.html`.
3. Approve the Plan, because it exports.
4. Run it on DuckDB with Northwind attached read-only, exporting the late orders by country.
5. Write the PlanRun's report.
6. If Ollama is up, ask the pinned model for ticket 403's Request and show its Plan beside the
   written one. It is not run: a Plan from a Request runs only once a person approves it. With
   Ollama down, the demo says so and still finishes (rule 11).

    uv run python scripts/demo_intent.py <out>

Northwind is a PostgreSQL dump, so the demo needs DATAFOUNDRY_BENCHMARK_DATABASE_URL (a
maintenance database URL); the stripped copy is built there once, as for Schema Archaeologist's
evaluation. App state is in memory; nothing touches the app database.
Writes into <out> (refused if it exists):

    plan/plan.json, plan.html              the Plan, before and after its Approval
    runs/<run-id>/result.parquet           the result, and the run's own files
    exports/late_orders_by_country/        what the Intent exported
    report/plan_run.json, plan_run.html    the PlanRun's report
    request-plan/plan.json, plan.html      the Plan the model wrote, if Ollama is up

Exits 1 when the run fails.
"""

import argparse
import os
import sys
import uuid
from importlib.resources import files
from pathlib import Path

from datafoundry_cli.code_commit import code_commit
from intent_compiler import api as intent
from schema_archaeologist import api as sa

EXAMPLE = "examples/late_orders.yaml"
# Ticket 403's Request, the one `late_orders.yaml` writes by hand.
REQUEST = (
    "customers with orders shipped after the required date, grouped by country, with the late"
    " order value, checked, exported as a report"
)


def demo(url: str, password: str | None, out: Path, schema: str = "public") -> int:
    """The worked example on the Northwind at `url`, whose tables are in `schema`."""
    adapters = sa.in_memory()
    source = sa.add_source(adapters, name="northwind", url=url)
    snapshot = sa.take_snapshot(adapters, source, password).snapshot
    print(f"Registered northwind and took snapshot {snapshot.id}.")

    text = files("intent_compiler").joinpath(EXAMPLE).read_text(encoding="utf-8")
    written = intent.load_yaml(text.replace("table: public.", f"table: {schema}."))
    store = intent.in_memory()
    sources = intent.SchemaArchaeologistSources(adapters)
    trace_id = uuid.uuid4().hex
    attempt = intent.compile_intent(store, sources, written, origin="file", trace_id=trace_id)
    print(f"\nPlan {attempt.id}, SHA-256 {attempt.plan_hash}")
    for line in intent.plan_lines(attempt):
        print(line)
    if attempt.plan is None:
        return 1

    approval = intent.approve_plan(store, attempt.id, approved_by="demo", trace_id=trace_id)
    print(f"\nApproved by {approval.approved_by}: the Plan exports.")
    intent.write_plan_report(intent.plan_report(store, attempt.id), out / "plan")

    run, outcome = intent.run(
        store,
        sources,
        attempt.id,
        password=password,
        trace_id=trace_id,
        code_commit=code_commit(),
        out=out / "exports",
        runs_root=out / "runs",
    )
    if not outcome.succeeded:
        print(f"The run failed at {run.failed_step}: {run.failure_class}.", file=sys.stderr)
    else:
        print(f"\n{run.result_rows} rows of {', '.join(outcome.result_columns)}; the first:")
        for row in outcome.preview[:5]:
            print("  " + "  ".join("" if value is None else str(value) for value in row))
        print(f"Exported {', '.join(run.exports)}")
    for path in intent.write_run_report(intent.run_report(store, run.id), out / "report"):
        print(f"Wrote {path}")
    _ask(store, sources, trace_id, out)
    return 0 if outcome.succeeded else 1


def _ask(store: intent.IntentStore, sources: intent.Sources, trace_id: str, out: Path) -> None:
    """Ticket 403's Request through the pinned model; its Plan is shown, never run."""
    print(f"\nAsking the model for ticket 403's Request: {REQUEST!r}")
    try:
        # Long enough for the first call, which loads the model.
        model = intent.request_model(timeout_s=180.0)
        found = intent.compile_request(
            store, sources, model, REQUEST, source="northwind", trace_id=trace_id
        )
    except intent.ModelUnavailableError as error:
        print(f"Ollama is not reachable or not usable ({error}); the written Intent needed none.")
        return
    print(f"{model.model} answered in {found.invocation.latency_ms} ms.")
    if found.reason_class:
        print(f"It refused ({found.reason_class}): {found.reason}")
        return
    if found.attempt is None:
        print(f"Its answer is not a usable Intent ({found.miss}):")
        for issue in found.issues:
            print(f"  {issue.describe()}")
        return
    print(f"Plan {found.attempt.id}, SHA-256 {found.attempt.plan_hash}")
    for line in intent.plan_lines(found.attempt):
        print(line)
    intent.write_plan_report(intent.plan_report(store, found.attempt.id), out / "request-plan")
    print("It is not run: a Plan from a Request runs only after a person approves it.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="A new directory for everything the demo writes.")
    args = parser.parse_args()
    out: Path = args.out.expanduser()
    if out.exists():
        print(f"{out} already exists; the demo never overwrites.", file=sys.stderr)
        return 2
    server = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if not server:
        print("Set DATAFOUNDRY_BENCHMARK_DATABASE_URL to a PostgreSQL server.", file=sys.stderr)
        return 2
    prepared = sa.prepare_postgres(sa.load_benchmark("northwind"), server)
    out.mkdir(parents=True)
    return demo(prepared.source.url, prepared.password, out)


if __name__ == "__main__":
    sys.exit(main())
