"""Composition root for the `datafoundry` command."""

import getpass
import json
import logging
import os
import platform
import shutil
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from collections.abc import Sequence
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal

import typer

from contract_breaker import api as contract
from data_mirage import api as mirage
from datafoundry_api import rows, server
from datafoundry_cli import logs
from datafoundry_cli.code_commit import code_commit
from intent_compiler import api as intent
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api

logger = logging.getLogger(__name__)

# Pretty tracebacks off: they can print locals, and `run` reports errors itself.
app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)
source_app = typer.Typer(no_args_is_help=True, help="Register and list DataSources.")
snapshot_app = typer.Typer(no_args_is_help=True, help="Take, compare and list SchemaSnapshots.")
run_app = typer.Typer(no_args_is_help=True, help="List and compare AnalysisRuns.")
app.add_typer(source_app, name="source")
app.add_typer(snapshot_app, name="snapshot")
app.add_typer(run_app, name="run")
verdict_app = typer.Typer(
    no_args_is_help=True,
    help="Accept or reject a claim. A rejected claim is not selected again in later runs of "
    "its source, until a later accept.",
)
app.add_typer(verdict_app, name="verdict")
dataset_app = typer.Typer(no_args_is_help=True, help="Inspect and list SyntheticDatasets.")
app.add_typer(dataset_app, name="dataset")
autopsy_app = typer.Typer(no_args_is_help=True, help="Investigate failed pipeline runs.")
app.add_typer(autopsy_app, name="autopsy")
contract_app = typer.Typer(no_args_is_help=True, help="Test an API against its OpenAPI contract.")
app.add_typer(contract_app, name="contract")
intent_app = typer.Typer(
    no_args_is_help=True,
    help="Compile an Intent into a Plan, approve it and run it read-only on DuckDB.",
)
app.add_typer(intent_app, name="intent")
storage_app = typer.Typer(
    no_args_is_help=True,
    help="List the files DataFoundry keeps on this machine, and clear old ones.",
)
app.add_typer(storage_app, name="storage")

# Every command's logged name. A test checks this matches the registered commands.
COMMANDS: dict[tuple[str, ...], str] = {
    ("source", "add"): "source add",
    ("source", "mark"): "source mark",
    ("source", "list"): "source list",
    ("snapshot", "take"): "snapshot take",
    ("snapshot", "diff"): "snapshot diff",
    ("snapshot", "list"): "snapshot list",
    ("run", "list"): "run list",
    ("analyze",): "analyze",
    ("report",): "report",
    ("document",): "document",
    ("export",): "export",
    ("run", "diff"): "run diff",
    ("eval",): "eval",
    ("narrate-eval",): "narrate-eval",
    ("verdict", "accept"): "verdict accept",
    ("verdict", "reject"): "verdict reject",
    ("generate",): "generate",
    ("dataset", "report"): "dataset report",
    ("dataset", "eval"): "dataset eval",
    ("dataset", "list"): "dataset list",
    ("dataset", "diff"): "dataset diff",
    ("autopsy", "simulate"): "autopsy simulate",
    ("autopsy", "ingest"): "autopsy ingest",
    ("autopsy", "split"): "autopsy split",
    ("autopsy", "investigate"): "autopsy investigate",
    ("autopsy", "investigations"): "autopsy investigations",
    ("autopsy", "incidents"): "autopsy incidents",
    ("autopsy", "eval"): "autopsy eval",
    ("autopsy", "report"): "autopsy report",
    ("autopsy", "narrate"): "autopsy narrate",
    ("autopsy", "narrate-eval"): "autopsy narrate-eval",
    ("autopsy", "verdict"): "autopsy verdict",
    ("autopsy", "recovery-plan"): "autopsy recovery-plan",
    ("contract", "run"): "contract run",
    ("contract", "replay"): "contract replay",
    ("contract", "report"): "contract report",
    ("contract", "verdict"): "contract verdict",
    ("contract", "eval"): "contract eval",
    ("intent", "compile"): "intent compile",
    ("intent", "plan"): "intent plan",
    ("intent", "approve"): "intent approve",
    ("intent", "run"): "intent run",
    ("intent", "report"): "intent report",
    ("intent", "eval"): "intent eval",
    ("status",): "status",
    ("storage", "list"): "storage list",
    ("storage", "clear"): "storage clear",
    ("demo",): "demo",
    ("serve",): "serve",
}


def _print_version(value: bool) -> None:
    if value:
        typer.echo(version("datafoundry-cli"))
        raise typer.Exit


@app.callback()
def main(
    show_version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_print_version, is_eager=True, help="Print the version."
        ),
    ] = False,
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Show DEBUG events on stderr.")
    ] = False,
) -> None:
    """DataFoundry: AI-assisted data engineering, local-first."""


def state_file() -> Path:
    """Where local app state is kept: in DATAFOUNDRY_STATE_DIR, else in the person's application
    data folder. Used when DATAFOUNDRY_DATABASE_URL names no PostgreSQL (ADR 0026)."""
    folder = os.environ.get("DATAFOUNDRY_STATE_DIR")
    if not folder and platform.system() == "Linux":
        # Typer would name the folder for settings, which people often copy to other machines.
        data = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
        folder = str(Path(data) / "datafoundry")
    return Path(folder or typer.get_app_dir("DataFoundry", roaming=False)).absolute() / "state.db"


def _database_url(module: str) -> str:
    url = os.environ.get("DATAFOUNDRY_DATABASE_URL")
    if not url:
        raise api.CatalogError(
            f"{module} keeps its state in PostgreSQL only: set DATAFOUNDRY_DATABASE_URL to the app"
            " database."
        )
    return url


def adapters() -> api.Adapters:
    """The app-state adapters. Tests replace this function."""
    url = os.environ.get("DATAFOUNDRY_DATABASE_URL")
    return api.connect(url) if url else api.connect_file(state_file())


def datasets() -> mirage.DatasetRepository:
    """Data Mirage's SyntheticDataset records. Tests replace this function."""
    return mirage.connect(_database_url("Data Mirage"))


def autopsy_store() -> autopsy.Store:
    """Pipeline Autopsy's app state. Tests replace this function."""
    return autopsy.connect(_database_url("Pipeline Autopsy"))


def contract_store() -> contract.ContractRunRepository:
    """ContractBreaker's stored ContractRuns. Tests replace this function."""
    return contract.connect(_database_url("ContractBreaker"))


def intent_store() -> intent.IntentStore:
    """Intent Compiler's Intents, Plans, Approvals and PlanRuns. Tests replace this function."""
    return intent.connect(_database_url("Intent Compiler"))


def _every_state() -> tuple[
    api.Adapters,
    mirage.DatasetRepository,
    autopsy.Store,
    intent.IntentStore,
    contract.ContractRunRepository,
]:
    """All five modules' app state. Without PostgreSQL the other four have none: they are empty."""
    if os.environ.get("DATAFOUNDRY_DATABASE_URL"):
        return adapters(), datasets(), autopsy_store(), intent_store(), contract_store()
    return (
        adapters(),
        mirage.in_memory(),
        autopsy.in_memory(),
        intent.in_memory(),
        contract.in_memory(),
    )


def _ollama_url() -> str | None:
    host = os.environ.get("OLLAMA_HOST")
    if host and not host.startswith("http"):
        host = f"http://{host}"
    return host or None


def autopsy_narrator(model: str) -> autopsy.NarrationModel:
    """The local Ollama model; OLLAMA_HOST, when set, is its URL. Tests replace this function."""
    return autopsy.narrator(model, url=_ollama_url())


def intent_model(model: str, timeout_s: float) -> intent.RequestModel:
    """Intent Compiler's local Ollama model, like `narrator`. Tests replace this function."""
    return intent.request_model(model, url=_ollama_url(), timeout_s=timeout_s)


def narrator(model: str) -> api.NarrationModel:
    """Schema Archaeologist's local Ollama model, like `autopsy_narrator`. Tests replace it."""
    return api.narrator(model, url=_ollama_url())


@source_app.command("add")
def source_add(
    name: Annotated[str, typer.Argument(help="A short name for the source.")],
    url: Annotated[
        str,
        typer.Argument(
            help="postgresql://user@host/db, mysql://user@host/db (or mariadb://),"
            " sqlite:///path, duckdb:///path or files:///folder, with no password."
        ),
    ],
    password_env: Annotated[
        str | None,
        typer.Option(help="Name of the environment variable that holds the password."),
    ] = None,
    allow_remote: Annotated[
        bool,
        typer.Option(
            "--allow-remote",
            help="Allow a MySQL or MariaDB server on another machine. Its certificate is not "
            "verified, so use a trusted network.",
        ),
    ] = False,
    production: Annotated[
        bool,
        typer.Option("--production", help="Mark it production: listed, but never read."),
    ] = False,
) -> None:
    """Register a DataSource. Prints its ID."""
    source = api.add_source(
        adapters(),
        name=name,
        url=url,
        password_env=password_env,
        allow_remote=allow_remote,
        production=production,
    )
    typer.echo(source.id)


@source_app.command("mark")
def source_mark(
    name: Annotated[str, typer.Argument(help="The source's name.")],
    production: Annotated[
        bool,
        typer.Option(
            "--production/--not-production",
            help="Whether every module refuses to read the source.",
        ),
    ],
) -> None:
    """Mark a DataSource as production, or clear the mark. No module opens a source marked
    production; what is already stored about it stays readable."""
    source = api.mark_source(adapters(), name, production=production)
    typer.echo(f"{source.name} {'production' if source.production else 'not production'}")


AsJson = Annotated[bool, typer.Option("--json", help="Print JSON instead of a table.")]
SourceName = Annotated[str | None, typer.Option("--source", help="Only this source's, by name.")]


@source_app.command("list")
def source_list(as_json: AsJson = False) -> None:
    """List DataSources, newest first."""
    _print_rows(rows.sources(adapters()), as_json)


@snapshot_app.command("take")
def snapshot_take(
    source: Annotated[str, typer.Argument(help="The source's name.")],
) -> None:
    """Snapshot a source's structure. Prints the snapshot ID and whether it is new."""
    wired = adapters()
    data_source = api.readable_source(wired, source)
    result = api.take_snapshot(wired, data_source, _password(data_source))
    typer.echo(f"{result.snapshot.id} {'unchanged' if result.unchanged else 'created'}")


@snapshot_app.command("diff")
def snapshot_diff(
    old: Annotated[str, typer.Argument(help="The earlier snapshot's ID.")],
    new: Annotated[str, typer.Argument(help="The later snapshot's ID.")],
) -> None:
    """Print what changed between two snapshots."""
    lines = api.diff_snapshots(adapters(), _snapshot_id(old), _snapshot_id(new))
    typer.echo("\n".join(lines) if lines else "No changes.")


@snapshot_app.command("list")
def snapshot_list(source: SourceName = None, as_json: AsJson = False) -> None:
    """List SchemaSnapshots, newest first. `unchanged` means the same structure as the
    source's previous snapshot."""
    _print_rows(rows.snapshots(adapters(), source), as_json)


@app.command("analyze")
def analyze(
    source: Annotated[str, typer.Argument(help="The source's name.")],
    model: Annotated[
        Path | None,
        typer.Option(help="A scoring model file to use instead of the one this release ships."),
    ] = None,
    narrate: Annotated[
        bool,
        typer.Option(
            help=f"Ask the local Ollama model ({api.NARRATION_MODEL}) to explain each selected"
            " Relationship; only answers that pass the checks against its Evidence are kept."
            " Optional: with Ollama down the run completes without them."
        ),
    ] = False,
    no_values: Annotated[
        bool,
        typer.Option(
            "--no-values",
            help="Store no value read from the source: columns lose their minimum and maximum,"
            " and an error its text. The claims are the same.",
        ),
    ] = False,
) -> None:
    """Analyze a source's latest snapshot. Prints the AnalysisRun ID."""
    wired = adapters()
    data_source = api.readable_source(wired, source)
    config = None
    if model is not None:
        scoring_model, sha256 = api.load_model(model)
        config = api.RunConfig(model=scoring_model, model_sha256=sha256)
    run = api.analyze(
        wired,
        data_source,
        _password(data_source),
        trace_id=logs.trace_id_var.get(),
        code_commit=code_commit(),
        config=config,
        narrator=narrator(api.NARRATION_MODEL) if narrate else None,
        store_values=not no_values,
    )
    claims = api.get_claims(wired, run.id)
    counts = {
        kind: sum(c.kind == kind for c in claims)
        for kind in ("key", "relationship", "finding", "role")
    }
    typer.echo(f"{run.id} {run.status}")
    typer.echo(
        f"{counts['key']} Keys, {counts['relationship']} Relationships, "
        f"{counts['finding']} Findings, {counts['role']} roles. "
        f"Inspect them with `datafoundry report {run.id}`.",
        err=True,
    )
    typer.echo(run.metadata.values_line(), err=True)
    typer.echo(run.metadata.checks_line(), err=True)
    typer.echo(run.metadata.undecided_line(), err=True)
    narration = run.metadata.narration
    if narration is not None:
        valid = sum(n.valid for n in narration.claims)
        typer.echo(
            f"Narrated {valid} of {len(narration.claims)} Relationships; the report shows them.",
            err=True,
        )


@app.command("report")
def report(
    run_id: Annotated[str, typer.Argument(help="The AnalysisRun's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Directory to write to. Default: ~/.datafoundry/reports/<run-id>/."),
    ] = None,
) -> None:
    """Write a run's report: run.json and the offline page run.html. Prints both paths.

    The undecided claims, which the run nearly selected and a person can accept or reject, are
    listed on stderr.
    """
    run = _uuid(run_id, "run")
    directory = out or Path.home() / ".datafoundry" / "reports" / str(run)
    built = api.build_report(adapters(), run)
    typer.echo(api.write_json_report(built, directory))
    typer.echo(api.write_html_report(built, directory))
    typer.echo(built.run.metadata.undecided_line(), err=True)
    for claim in built.undecided:
        verdict = built.verdicts.get(claim.id)
        standing = f" [{verdict.decision}ed]" if verdict else ""
        typer.echo(
            f"Undecided {claim.kind} {claim.id}{standing}: {claim.describe()}. {claim.reason}",
            err=True,
        )


@app.command("document")
def document(
    run_id: Annotated[str, typer.Argument(help="The AnalysisRun's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Directory to write to. Default: ~/.datafoundry/reports/<run-id>/."),
    ] = None,
) -> None:
    """Write document.html: the run's tables, Keys, joins and open questions, in plain words for a
    colleague. Prints its path.

    It is made to be sent: one offline page with names and counts, and no score or value from the
    source. `report` writes the pages with both.
    """
    run = _uuid(run_id, "run")
    directory = out or Path.home() / ".datafoundry" / "reports" / str(run)
    typer.echo(api.write_document(api.run_document(adapters(), run), directory))
    typer.echo(
        "It holds the names of your tables and columns, and counts: read it before you send it."
        " Send this file only: run.json and run.html, which `report` writes, can hold values from"
        " the source.",
        err=True,
    )


@app.command("export")
def export(
    run_id: Annotated[str, typer.Argument(help="The AnalysisRun's ID.")],
    output_format: Annotated[
        api.ExportFormat,
        typer.Option("--format", help="DDL for the source's dialect, or a diagram."),
    ] = api.ExportFormat.SQL,
    min_confidence: Annotated[
        float | None,
        typer.Option(
            min=0.0,
            max=1.0,
            help="Also export every Key and Relationship the run selected at this confidence"
            " or above, unless rejected.",
        ),
    ] = None,
    validate: Annotated[
        str | None,
        typer.Option(
            help="URL of an empty scratch database of the source's kind, with no password: the"
            " snapshot's tables are created there, the DDL applied, and all of it rolled back."
        ),
    ] = None,
) -> None:
    """Print the run's accepted Keys and Relationships as DDL, DBML or a Mermaid ER diagram.

    Relationships the data contradicts are not exported: their Findings go to stderr. Nor are
    undecided claims, not even accepted ones: the run did not select them.
    """
    exported = api.export_run(adapters(), _uuid(run_id, "run"), min_confidence=min_confidence)
    typer.echo(api.render(exported, output_format), nl=False)
    for finding in exported.findings:
        typer.echo(f"Finding {finding.id}: {finding.message}", err=True)
    if validate is None:
        return
    failure = api.validate_on_shadow(validate, exported)
    if failure is not None:
        statement, error = failure
        typer.echo(f"Validation failed on the shadow database.\n{statement}\n{error}", err=True)
        raise typer.Exit(1)
    typer.echo("The DDL applies to the snapshot's tables on the shadow database.", err=True)


@run_app.command("list")
def run_list(source: SourceName = None, as_json: AsJson = False) -> None:
    """List AnalysisRuns, newest first, with their Key, Relationship and Finding counts."""
    _print_rows(rows.runs(adapters(), source), as_json)


@run_app.command("diff")
def run_diff(
    old: Annotated[str, typer.Argument(help="The earlier run's ID.")],
    new: Annotated[str, typer.Argument(help="The later run's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Directory to write to. Default: ~/.datafoundry/reports/<old>-<new>/."),
    ] = None,
) -> None:
    """Compare the claims of two runs of one source: diff.json and the offline page diff.html.
    Prints both paths."""
    old_id, new_id = _uuid(old, "run"), _uuid(new, "run")
    diff = api.diff_runs(adapters(), old_id, new_id)
    directory = out or Path.home() / ".datafoundry" / "reports" / f"{old_id}-{new_id}"
    for path in api.write_diff(diff, directory):
        typer.echo(path)
    claims = diff.claims
    typer.echo(
        f"{len(claims.added)} added, {len(claims.removed)} removed, {len(claims.changed)} "
        f"changed confidence by more than {diff.threshold}, {claims.unchanged} unchanged.",
        err=True,
    )


Note = Annotated[str | None, typer.Option(help="Why, in a sentence. Shown in later reports.")]
By = Annotated[str | None, typer.Option("--by", help="Who decided. Default: your OS username.")]


def _verdict(claim_id: str, decision: api.Decision, note: str | None, by: str | None) -> None:
    verdict = api.record_verdict(
        adapters(),
        _uuid(claim_id, "claim"),
        decision,
        decided_by=by or getpass.getuser(),
        note=note,
    )
    typer.echo(verdict.id)


@verdict_app.command("accept")
def verdict_accept(
    claim_id: Annotated[str, typer.Argument(help="The claim's ID, from the run report.")],
    note: Note = None,
    by: By = None,
) -> None:
    """Record that a claim is right. Prints the Verdict's ID."""
    _verdict(claim_id, "accept", note, by)


@verdict_app.command("reject")
def verdict_reject(
    claim_id: Annotated[str, typer.Argument(help="The claim's ID, from the run report.")],
    note: Note = None,
    by: By = None,
) -> None:
    """Record that a claim is wrong. Prints the Verdict's ID."""
    _verdict(claim_id, "reject", note, by)


@app.command("eval")
def evaluate(
    benchmark: Annotated[
        list[str] | None,
        typer.Option(help="A benchmark to include; repeat it. Default: every benchmark."),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(help="New directory to write to. Default: ~/.datafoundry/evaluations/<id>/."),
    ] = None,
    engine: Annotated[
        str | None,
        typer.Option(
            help="postgresql or sqlite. Default: postgresql when "
            "DATAFOUNDRY_BENCHMARK_DATABASE_URL is set, else sqlite."
        ),
    ] = None,
) -> None:
    """Leave-one-database-out evaluation on the benchmarks. Prints the report's path.

    Needs no app database. Downloads pinned benchmark files on first use. On PostgreSQL, each
    benchmark gets its own database on the server at DATAFOUNDRY_BENCHMARK_DATABASE_URL.
    """
    names, chosen, server_url = _benchmarks(benchmark or api.benchmark_names(), out, engine)
    report = api.evaluate(
        names,
        trace_id=logs.trace_id_var.get(),
        code_commit=code_commit(),
        engine=chosen,
        server_url=server_url,
    )
    directory = out or Path.home() / ".datafoundry" / "evaluations" / str(report.id)
    for check in report.pass_bar:
        mark = "pass" if check.passed else "FAIL"
        typer.echo(
            f"{mark}  {check.name}: {check.actual:.3f} (bar {check.threshold:.3f})", err=True
        )
    for sure in report.decisions:
        typer.echo(f"  {sure}", err=True)
    typer.echo(f"Pass bar {'met' if report.passed else 'missed'}.", err=True)
    for shown in report.shown_recall:
        typer.echo(f"{shown}.", err=True)
    added = [d.undecided or 0 for d in report.databases]
    typer.echo(
        f"Undecided claims add {sum(added) / len(added):.1f} rows per database to review.", err=True
    )
    if report.pooled_dirty_relationships and report.pooled_orphan_findings:
        found = sum(d.violated_declaration_found for d in report.dirty)
        typer.echo(
            f"Dirty variants: Relationship recall {report.pooled_dirty_relationships.recall:.3f} "
            f"(clean {report.pooled_relationships.recall:.3f}); orphaned-values Findings "
            f"precision {report.pooled_orphan_findings.precision:.3f}, recall "
            f"{report.pooled_orphan_findings.recall:.3f}; violated declarations reported "
            f"{found} of {len(report.dirty)}.",
            err=True,
        )
    typer.echo(api.write_evaluation(report, directory))


def _benchmarks(
    names: Sequence[str], out: Path | None, engine: str | None
) -> tuple[list[str], Literal["sqlite", "postgresql"], str | None]:
    """The benchmarks and engine an evaluation runs on, checked before it starts."""
    known = api.benchmark_names()
    unknown = sorted(set(names) - set(known))
    if unknown:
        raise api.EvaluationError(
            f"Unknown benchmark {', '.join(unknown)}. Choose from {', '.join(known)}."
        )
    if out is not None and out.exists():
        raise api.EvaluationError(
            f"{out} already exists; evaluation reports are never overwritten."
        )
    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    chosen = engine or ("postgresql" if server_url else "sqlite")
    if chosen not in ("postgresql", "sqlite"):
        raise typer.BadParameter(f"{chosen!r} is not postgresql or sqlite.")
    if chosen == "postgresql" and not server_url:
        raise api.EvaluationError(
            "Set DATAFOUNDRY_BENCHMARK_DATABASE_URL to a PostgreSQL maintenance database URL."
        )
    typer.echo(f"Evaluating on {chosen}.", err=True)
    return list(names), "postgresql" if chosen == "postgresql" else "sqlite", server_url


@app.command("narrate-eval")
def narrate_eval(
    model: Annotated[str, typer.Option(help="A pinned Ollama model.")] = api.NARRATION_MODEL,
    benchmark: Annotated[
        list[str] | None,
        typer.Option(
            help="A benchmark to include; repeat it. Default: the development set, Chinook and"
            " TPC-H. Score the others once per prompt version; never tune on them."
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(
            help="New directory to write to."
            " Default: ~/.datafoundry/evaluations/sa-narration-<trace>/."
        ),
    ] = None,
    engine: Annotated[
        str | None,
        typer.Option(
            help="postgresql or sqlite. Default: postgresql when "
            "DATAFOUNDRY_BENCHMARK_DATABASE_URL is set, else sqlite."
        ),
    ] = None,
) -> None:
    """Evaluate Narrations of every Relationship `analyze` selects on the benchmarks, with one
    model, against ticket 018's pass bar (validity at least 0.95). Writes
    narration_evaluation.json and prints its path. Local only: needs Ollama and the pinned
    model."""
    names, chosen, server_url = _benchmarks(benchmark or list(api.DEVELOPMENT_SET), out, engine)
    trace_id = logs.trace_id_var.get()
    directory = out or Path.home() / ".datafoundry" / "evaluations" / f"sa-narration-{trace_id}"
    report = api.evaluate_narration(
        names,
        narrator(model),
        trace_id=trace_id,
        code_commit=code_commit(),
        engine=chosen,
        server_url=server_url,
        progress=lambda line: typer.echo(line, err=True),
    )
    typer.echo(
        f"{'pass' if report.passed else 'MISS'}  validity {report.validity:.2f},"
        f" median {report.median_latency_ms / 1000:.2f} s, {len(report.cases)} cases",
        err=True,
    )
    for failure, count in sorted(report.failures.items()):
        typer.echo(f"{failure}: {count}", err=True)
    typer.echo(api.write_narration_evaluation(report, directory))


GeneratorOption = Annotated[
    mirage.GeneratorName,
    typer.Option(
        help="sdv needs the optional sdv extra (ADR 0011). dp is experimental and needs"
        " --epsilon (ADR 0013).",
    ),
]
Epsilon = Annotated[
    float | None,
    typer.Option(
        help="Experimental: the dp generator's privacy-loss budget per table, from 1e-6. It"
        " covers the noisy value shares and rank correlations of the modelled columns; value"
        " sets (labels and columns with at most 50 distinct values), ranges, decimal places,"
        " row counts, keys, links and the record are not covered (ADR 0013).",
    ),
]


@app.command("generate")
def generate(
    run_id: Annotated[str, typer.Argument(help="The AnalysisRun to generate from.")],
    seed: Annotated[
        int,
        typer.Option(
            min=0, help="Seed; the same seed gives the same data (not with --generator dp)."
        ),
    ] = 0,
    generator: GeneratorOption = "gaussian_copula",
    epsilon: Epsilon = None,
    out_format: Annotated[
        str,
        typer.Option(
            help="sqlite (a file), parquet (a folder) or postgresql (a database).",
        ),
    ] = "sqlite",
    out: Annotated[
        str | None,
        typer.Option(
            help="New SQLite file or Parquet folder, or the URL of a new PostgreSQL database"
            " without a password (set PGPASSWORD or use ~/.pgpass)."
            " Default: ~/.datafoundry/datasets/<dataset-id>[.sqlite].",
        ),
    ] = None,
    scale: Annotated[
        float,
        typer.Option(
            help="Row counts over the source's: 10 for a copy ten times larger, 0.5 for one"
            " half the size. Lookup tables keep theirs; a run without role claims scales"
            " every table.",
        ),
    ] = 1.0,
    keep: Annotated[
        list[str] | None,
        typer.Option(
            help="A table that keeps the source's row count at any scale, by its qualified"
            " name (schema.table); repeat it.",
        ),
    ] = None,
    max_rows: Annotated[
        int,
        typer.Option(
            min=1,
            help="Refuse to generate more rows than this in all; each takes about 1 KB of"
            " memory while generating.",
        ),
    ] = mirage.MAX_ROWS,
    series: Annotated[
        str | None,
        typer.Option(
            help="Add the copy to this named series of one source's datasets; its parent is"
            " the series' latest version.",
        ),
    ] = None,
    baseline: Annotated[
        bool,
        typer.Option(
            "--baseline/--no-baseline",
            help="Also measure the independent-marginals baseline, to compare the copy's"
            " fidelity with. Without it the copy is the same and the run is about a third"
            " shorter.",
        ),
    ] = True,
) -> None:
    """Generate a synthetic copy of a run's source. Prints the SyntheticDataset ID.

    Keys and Relationships come from the run: declared ones plus inferred ones not rejected.
    With --scale, entity and fact tables scale, junction and history tables scale with the
    tables they reference, and lookup tables keep their row counts (the run's role claims).
    A Parquet folder holds one file per table and a manifest with the Keys and Relationships.
    A PostgreSQL database is created, never reused, and never the source's. The JSON record
    goes beside the file or folder, or for a database to ~/.datafoundry/datasets/. Nothing is
    ever overwritten.
    """
    records = datasets()  # first: it says so when there is no PostgreSQL
    generation = mirage.generate(
        adapters(),
        _uuid(run_id, "run"),
        datasets=records,
        password_of=_env_password,
        trace_id=logs.trace_id_var.get(),
        code_commit=code_commit(),
        seed=seed,
        generator=generator,
        out=out,
        out_format=out_format,
        scale=scale,
        keep=keep or (),
        max_rows=max_rows,
        epsilon=epsilon,
        series=series,
        with_baseline=baseline,
    )
    typer.echo(generation.dataset.id)
    typer.echo(f"Wrote {generation.target} and {generation.record_path}.", err=True)
    if scale != 1:
        rules = generation.dataset.config.table_rules
        kept = [name for name, rule in rules.items() if rule.rule == "keep"]
        typer.echo(
            f"Scale {scale:g}; source row counts kept for {', '.join(kept) or 'no table'}.",
            err=True,
        )
    if generator == "dp":
        typer.echo(_DP_LIMITS, err=True)
    if series is not None:
        parent = generation.dataset.parent_id
        typer.echo(
            f"Series {series}: " + (f"parent {parent}." if parent else "its first version."),
            err=True,
        )
    k = generation.dataset.config.rare_label_min_rows
    warnings = generation.dataset.privacy_risk.warnings
    for warning in warnings:
        where = f"{warning.table}.{warning.column}" if warning.column else warning.table
        typer.echo(
            f"Privacy-risk warning: {_PRIVACY_WARNINGS[warning.kind].format(k=k)} in {where}.",
            err=True,
        )
    typer.echo(
        f"{len(warnings)} privacy-risk warnings. These are risk measurements,"
        " not a privacy guarantee or proof of anonymity.",
        err=True,
    )
    minimum = generation.dataset.config.rare_copy_min_held_out_rows
    unjudged = [
        t.table
        for t in generation.dataset.privacy_risk.tables
        if t.held_out_rows is not None and not t.judged(minimum)
    ]
    if unjudged:
        typer.echo(
            f"Copying not judged (too few held-out or generated rows): {', '.join(unjudged)}.",
            err=True,
        )
    typer.echo(f"Inspect it with `datafoundry dataset report {generation.dataset.id}`.", err=True)


@dataset_app.command("report")
def dataset_report(
    dataset_id: Annotated[str, typer.Argument(help="The SyntheticDataset's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Directory to write to. Default: ~/.datafoundry/reports/<dataset-id>/."),
    ] = None,
) -> None:
    """Write a SyntheticDataset's report from its stored record: dataset.json and the offline
    page dataset.html. Prints both paths."""
    dataset = mirage.get_dataset(datasets(), _uuid(dataset_id, "dataset"))
    directory = out or Path.home() / ".datafoundry" / "reports" / str(dataset.id)
    typer.echo(mirage.write_json_report(dataset, directory))
    typer.echo(mirage.write_html_report(dataset, directory))


@dataset_app.command("list")
def dataset_list(
    run: Annotated[str | None, typer.Option(help="Only this AnalysisRun's, by ID.")] = None,
    series: Annotated[str | None, typer.Option(help="Only this series' versions.")] = None,
    as_json: AsJson = False,
) -> None:
    """List SyntheticDatasets, newest first."""
    _print_rows(
        rows.datasets(datasets(), None if run is None else _uuid(run, "run"), series), as_json
    )


@dataset_app.command("diff")
def dataset_diff(
    old: Annotated[str, typer.Argument(help="The earlier SyntheticDataset's ID.")],
    new: Annotated[str, typer.Argument(help="The later SyntheticDataset's ID.")],
) -> None:
    """Print what changed between two SyntheticDatasets: series, parent, run and snapshot,
    config, row counts, and the Fidelity and Privacy-risk deltas."""
    records = datasets()  # first: it says so when there is no PostgreSQL
    lines = mirage.diff_datasets(adapters(), records, _uuid(old, "dataset"), _uuid(new, "dataset"))
    typer.echo("\n".join(lines))


@dataset_app.command("eval")
def dataset_eval(
    benchmark: Annotated[
        list[str] | None,
        typer.Option(help="A benchmark to include; repeat it. Default: every benchmark."),
    ] = None,
    seeds: Annotated[int, typer.Option(min=1, help="Seeds per benchmark: 0, 1, ...")] = 3,
    generator: GeneratorOption = "gaussian_copula",
    epsilon: Epsilon = None,
    out: Annotated[
        Path | None,
        typer.Option(
            help="New directory to write to. Default: ~/.datafoundry/evaluations/mirage-<trace>/."
        ),
    ] = None,
) -> None:
    """Evaluate Data Mirage on the benchmarks against ticket 106's pass bar. Prints the path.

    Needs no app database. Downloads pinned benchmark files on first use. PostgreSQL dumps
    (Northwind, Pagila, AdventureWorks) need DATAFOUNDRY_BENCHMARK_DATABASE_URL.
    """
    known = api.benchmark_names()
    names = benchmark or known
    unknown = sorted(set(names) - set(known))
    if unknown:
        raise typer.BadParameter(
            f"Unknown benchmark {', '.join(unknown)}. Choose from {', '.join(known)}."
        )
    trace_id = logs.trace_id_var.get()
    directory = out or Path.home() / ".datafoundry" / "evaluations" / f"mirage-{trace_id}"
    if directory.exists():
        raise mirage.GenerationError(f"{directory} already exists; reports are never overwritten.")
    report = mirage.evaluate_benchmarks(
        names,
        seeds=range(seeds),
        trace_id=trace_id,
        code_commit=code_commit(),
        server_url=os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL"),
        generator=generator,
        epsilon=epsilon,
    )
    for database in report.databases:
        missed = sorted({m for run in database.seeds for m in run.missed})
        seconds = database.summary.get("seconds")
        # No table reached the held-out minimum, so the rare-copy bar judged nothing.
        unjudged = any(
            run.error_class is None and run.max_assessed_rare_copy_excess is None
            for run in database.seeds
        )
        typer.echo(
            f"{'pass' if database.passed else 'MISS'}  {database.database}"
            f" ({len(database.seeds)} seeds, mean {seconds.mean if seconds else 0:.1f} s)"
            + (f": missed {', '.join(missed)}" if missed else "")
            + ("; rare-copy not judged (too few held-out rows)" if unjudged else ""),
            err=True,
        )
    typer.echo(mirage.write_mirage_evaluation(report, directory))


SourceFile = Annotated[
    Path | None,
    typer.Option(
        help="A SQLite file with Chinook's tables to run on instead of the benchmark, such as"
        " a copy from `datafoundry generate --out-format sqlite`."
    ),
]
CheckStep = Annotated[
    bool,
    typer.Option(
        "--check-step",
        help="Have Schema Archaeologist look for broken references in each join's tables. The"
        " runs take longer and rank no better; investigation.json names its claims.",
    ),
]


SimulatedWorkflow = Annotated[
    str,
    typer.Option("--workflow", help="The simulated pipeline: chinook_daily or chinook_marts."),
]


@autopsy_app.command("simulate")
def autopsy_simulate(
    scenario: Annotated[str, typer.Option(help="A Failure scenario's id.")],
    out: Annotated[Path, typer.Option(help="New directory to write the runs to.")],
    seed: Annotated[int, typer.Option(help="Seed for the data, noise and timing.")] = 0,
    magnitude: Annotated[str, typer.Option(help="mild, severe, or a number in (0, 1].")] = "severe",
    source: SourceFile = None,
    check_step: CheckStep = False,
    workflow: SimulatedWorkflow = "chinook_daily",
) -> None:
    """Run the simulated Chinook pipeline healthy, then with a Failure scenario injected. Writes
    one OpenLineage JSONL file per WorkflowRun and truth.json, and prints the failing run's path.

    Downloads Chinook on first use, unless --source names a file."""
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise FileExistsError(
            f"{out} exists and is not an empty directory; runs are never overwritten."
        )
    truth = autopsy.simulate(
        scenario,
        magnitude=magnitude,
        seed=seed,
        out=out,
        source=source,
        check_step=check_step,
        workflow=workflow,
    )
    typer.echo(
        f"{truth.scenario}: {truth.failure_class} at {truth.node}, magnitude {truth.magnitude},"
        f" {len(truth.healthy_runs)} healthy runs",
        err=True,
    )
    typer.echo(out / truth.failing_run)


@autopsy_app.command("ingest")
def autopsy_ingest(
    file: Annotated[
        Path, typer.Argument(help="One WorkflowRun's OpenLineage RunEvents, as JSONL.")
    ],
) -> None:
    """Store one WorkflowRun and its ExecutionEvents. Prints its ID. A file with an invalid
    event, or events of more than one WorkflowRun, stores nothing."""
    run = autopsy.ingest(autopsy_store(), file, trace_id=logs.trace_id_var.get())
    typer.echo(
        f"{run.event_count} events ({run.duplicates} duplicates dropped), {run.state}",
        err=True,
    )
    typer.echo(run.id)


@autopsy_app.command("split")
def autopsy_split(
    file: Annotated[Path, typer.Argument(help="OpenLineage RunEvents of many runs, as JSONL.")],
    out: Annotated[Path, typer.Option(help="Folder for one JSONL file per WorkflowRun.")],
) -> None:
    """Split a file that holds many WorkflowRuns, such as Airflow's OpenLineage file transport
    writes, into one file per run to `ingest`. Prints each file's path; overwrites nothing."""
    for path in autopsy.split_by_workflow_run(file, out):
        typer.echo(path)


@autopsy_app.command("investigate")
def autopsy_investigate(
    workflow_run_id: Annotated[str, typer.Argument(help="A stored WorkflowRun's ID.")],
) -> None:
    """Rank the WorkflowRun's lineage nodes as Suspects against the Workflow's last 30 earlier
    COMPLETE runs (at least 5), without runs that have an accepted Suspect, and store the
    Investigation. Prints its ID, and the top 3 to stderr."""
    found = autopsy.investigate(
        autopsy_store(),
        _uuid(workflow_run_id, "WorkflowRun"),
        trace_id=logs.trace_id_var.get(),
        code_commit=code_commit(),
    )
    counted = found.counted()
    typer.echo(f"{len(found.healthy_run_ids)} healthy runs compared", err=True)
    if found.baseline and found.baseline.excluded:
        typer.echo(
            f"{len(found.baseline.excluded)} left out: a Suspect of theirs was accepted", err=True
        )
    if found.blind:
        typer.echo(f"No input to compare for: {', '.join(found.blind)}", err=True)
    if not counted:
        typer.echo("No anomaly found.", err=True)
    for suspect in counted[:3]:
        strongest = suspect.evidence.observations[0]
        typer.echo(
            f"{suspect.rank}. {_shown(suspect.node)}  {suspect.failure_class}"
            f"  score {suspect.score:.2f}"
            f"  ({_shown(strongest.metric)})",
            err=True,
        )
    typer.echo(found.id)


@autopsy_app.command("investigations")
def autopsy_investigations(as_json: AsJson = False) -> None:
    """List stored Investigations, newest first, with each one's top counted Suspect (issue
    #210). The rows are those GET /api/investigations returns."""
    _print_rows(rows.investigations(autopsy_store()), as_json)


@autopsy_app.command("incidents")
def autopsy_incidents(
    namespace: Annotated[
        str, typer.Argument(help="An OpenLineage namespace; each Workflow in it is grouped apart.")
    ],
    window: Annotated[
        int, typer.Option(min=1, help="Consecutive runs within which a failure joins the last.")
    ] = autopsy.WINDOW_RUNS,
) -> None:
    """Group each Workflow's investigated failures into Incidents: the same top Suspect, node
    and failure class, each within --window consecutive runs of the one before. Computed from
    stored Investigations; nothing is stored. Prints one line per Incident, earliest first."""
    found = autopsy.incidents(autopsy_store(), namespace, window_runs=window)
    failures = sum(len(incident.members) for incident in found)
    typer.echo(
        f"{len(found)} incidents from {failures} investigated failures;"
        f" window {window} consecutive runs",
        err=True,
    )
    for incident in found:
        first, last = incident.members[0], incident.members[-1]
        typer.echo(
            f"{_shown(incident.job_name)}  {_shown(incident.node)}  {incident.failure_class}"
            f"  {len(incident.members)} failures"
            f"  {first.started_at:%Y-%m-%d %H:%M} to {last.started_at:%Y-%m-%d %H:%M}"
            f"  {','.join(str(member.investigation_id) for member in incident.members)}"
        )


@autopsy_app.command("verdict")
def autopsy_verdict(
    investigation_id: Annotated[str, typer.Argument(help="A stored Investigation's ID.")],
    node: Annotated[str, typer.Argument(help="A Suspect's node, e.g. job:ingest_invoices.")],
    decision: Annotated[str, typer.Argument(help="accept (it was a cause) or reject.")],
    note: Note = None,
    by: By = None,
) -> None:
    """Record a person's Verdict on one Suspect of an Investigation. Prints the Verdict's ID.
    The ranking never changes. Later Investigations show it as history, and no longer compare
    with a run that has an accepted Suspect."""
    if decision not in ("accept", "reject"):
        raise typer.BadParameter("accept or reject", param_hint="DECISION")
    verdict = autopsy.record_verdict(
        autopsy_store(),
        _uuid(investigation_id, "Investigation"),
        node,
        "accept" if decision == "accept" else "reject",
        decided_by=by or getpass.getuser(),
        note=note,
    )
    typer.echo(verdict.id)


@autopsy_app.command("recovery-plan")
def autopsy_recovery_plan(
    investigation_id: Annotated[str, typer.Argument(help="A stored Investigation's ID.")],
) -> None:
    """Store a RecoveryPlan for the Investigation's top Suspect: which Jobs to fix and rerun, in
    order, from fixed rules. It is advice that nobody has checked, and DataFoundry runs none of
    it. Prints the plan's ID, and its steps to stderr."""
    plan = autopsy.plan_recovery(
        autopsy_store(),
        _uuid(investigation_id, "Investigation"),
        trace_id=logs.trace_id_var.get(),
    )
    if plan.no_plan_reason:
        typer.echo(f"No plan. {plan.no_plan_reason}", err=True)
    else:
        typer.echo(autopsy.UNCHECKED, err=True)
    for number, step in enumerate(plan.steps, 1):
        typer.echo(f"{number}. {_shown(step.job)}  {step.action}", err=True)
    typer.echo(plan.id)


@autopsy_app.command("report")
def autopsy_report(
    investigation_id: Annotated[str, typer.Argument(help="A stored Investigation's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(
            help="Directory to write to. Default: ~/.datafoundry/reports/<investigation-id>/."
        ),
    ] = None,
) -> None:
    """Write an Investigation's report: investigation.json and the offline page
    investigation.html, with the lineage graph, Suspects and Evidence. Prints both paths."""
    found = _uuid(investigation_id, "Investigation")
    directory = out or Path.home() / ".datafoundry" / "reports" / str(found)
    built = autopsy.build_report(autopsy_store(), found)
    for path in autopsy.write_investigation_report(built, directory):
        typer.echo(path)


@autopsy_app.command("eval")
def autopsy_eval(
    holdout: Annotated[
        bool,
        typer.Option(
            "--holdout", help="Score the sealed holdout seeds and magnitudes; once per release."
        ),
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option(
            help="New directory to write to. Default: ~/.datafoundry/evaluations/autopsy-<trace>/."
        ),
    ] = None,
    source: SourceFile = None,
    check_step: CheckStep = False,
    workflow: SimulatedWorkflow = "chinook_daily",
) -> None:
    """Evaluate Investigations on the simulated Chinook pipeline against ticket 206's pass bar.
    Writes autopsy_evaluation.json and autopsy_evaluation.html and prints the JSON's path.

    Needs no app database. Downloads Chinook on first use, unless --source names a file."""
    trace_id = logs.trace_id_var.get()
    directory = out or Path.home() / ".datafoundry" / "evaluations" / f"autopsy-{trace_id}"
    if directory.exists():
        raise FileExistsError(f"{directory} already exists; reports are never overwritten.")
    report = autopsy.evaluate(
        trace_id=trace_id,
        code_commit=code_commit(),
        holdout=holdout,
        source=source,
        check_step=check_step,
        workflow=workflow,
        progress=lambda line: typer.echo(line, err=True),
    )
    m = report.metrics
    typer.echo(
        f"{'pass' if report.passed else 'MISS'}  AC@1 {m.ac1:.2f}, AC@3 {m.ac3:.2f},"
        f" false positives {m.false_positive_rate:.2f}, median {m.median_latency_s:.2f} s",
        err=True,
    )
    for line in report.missed:
        typer.echo(f"missed: {line}", err=True)
    for sure in report.decisions:
        typer.echo(f"  {sure}", err=True)
    json_path, _ = autopsy.write_autopsy_evaluation(report, directory)
    typer.echo(json_path)


NarrationModelName = Annotated[str, typer.Option("--model", help="A pinned Ollama model.")]


@autopsy_app.command("narrate")
def autopsy_narrate(
    investigation_id: Annotated[str, typer.Argument(help="A stored Investigation's ID.")],
    model: NarrationModelName = "qwen3:8b",
) -> None:
    """Ask the local Ollama model to explain the Investigation's top 3 Suspects. The answer is
    checked against the Evidence; valid or not, it is stored as a Narration. Prints its ID, and
    the statements to stderr. Optional: the ranking never depends on it. Exits 1 when the
    answer is rejected (it is still stored, as failed) or when Ollama is not running (nothing
    is stored)."""
    narration = autopsy.narrate(
        autopsy_store(),
        _uuid(investigation_id, "Investigation"),
        autopsy_narrator(model),
        trace_id=logs.trace_id_var.get(),
    )
    for statement in narration.statements:
        typer.echo(f"{statement.suspect}: {statement.text}", err=True)
    if not narration.valid:
        typer.echo(f"Narration rejected ({narration.rejection_reason}).", err=True)
    typer.echo(narration.id)
    if not narration.valid:
        raise typer.Exit(1)


@autopsy_app.command("narrate-eval")
def autopsy_narrate_eval(
    model: NarrationModelName = "qwen3:8b",
    out: Annotated[
        Path | None,
        typer.Option(
            help="New directory to write to."
            " Default: ~/.datafoundry/evaluations/narration-<trace>/."
        ),
    ] = None,
    holdout: Annotated[
        bool,
        typer.Option(
            help="Narrate ticket 213's 126 held-out cases instead. Score it once per prompt"
            " version; never tune on it."
        ),
    ] = False,
) -> None:
    """Evaluate Narrations of the 126 benchmark cases with one model against ticket 208's pass
    bar (validity and agreement at least 0.95). Writes narration_evaluation.json and prints its
    path. Local only: needs Ollama and the pinned model; takes minutes."""
    trace_id = logs.trace_id_var.get()
    directory = out or Path.home() / ".datafoundry" / "evaluations" / f"narration-{trace_id}"
    if directory.exists():
        raise FileExistsError(f"{directory} already exists; reports are never overwritten.")
    report = autopsy.evaluate_narration(
        autopsy_narrator(model),
        trace_id=trace_id,
        code_commit=code_commit(),
        holdout=holdout,
        progress=lambda line: typer.echo(line, err=True),
    )
    typer.echo(
        f"{'pass' if report.passed else 'MISS'}  validity {report.validity:.2f},"
        f" agreement {report.agreement:.2f}, median {report.median_latency_ms / 1000:.2f} s,"
        f" {len(report.cases)} cases",
        err=True,
    )
    for failure, count in sorted(report.failures.items()):
        typer.echo(f"{failure}: {count}", err=True)
    typer.echo(autopsy.write_narration_evaluation(report, directory))


@contract_app.command("run")
def contract_run(
    target: Annotated[
        str,
        typer.Option(help="`sample` (the shipped service) or a service's URL on this machine."),
    ] = "sample",
    spec: Annotated[
        str | None,
        typer.Option(help="The OpenAPI document: a file or a URL. The sample's by default."),
    ] = None,
    allow_local: Annotated[
        bool,
        typer.Option(
            "--allow-local",
            help="Allow a service by URL. It must resolve to this machine; it gets GET, HEAD "
            "and OPTIONS only.",
        ),
    ] = False,
    defect: Annotated[
        list[str] | None,
        typer.Option(help=f"A sample defect to switch on: {', '.join(contract.DEFECTS)}."),
    ] = None,
    seed: Annotated[int, typer.Option(help="Recorded with the run.")] = 0,
    max_requests: Annotated[int, typer.Option(min=1)] = contract.MAX_REQUESTS,
    max_time: Annotated[float, typer.Option(min=1, help="Seconds.")] = contract.MAX_TIME_S,
    rate: Annotated[float, typer.Option(min=0.1, help="Requests a second.")] = contract.RATE_PER_S,
    auth_header_env: Annotated[
        str | None,
        typer.Option(help="The environment variable holding the Authorization header's value."),
    ] = None,
    filter_header: Annotated[
        list[str] | None,
        typer.Option(help="Another header to remove from records, besides the credential ones."),
    ] = None,
    as_json: AsJson = False,
) -> None:
    """Test a service against its OpenAPI contract with the pinned Schemathesis, and print one
    Violation per failing check and operation, with its ID. The run is stored. Budgets apply
    to a service by URL only."""
    found = contract.run(
        contract_store(),
        target,
        trace_id=logs.trace_id_var.get(),
        code_commit=code_commit(),
        spec=spec,
        allow_local=allow_local,
        defects=defect or (),
        seed=seed,
        max_requests=max_requests,
        max_time_s=max_time,
        rate_per_s=rate,
        auth_header_env=auth_header_env,
        filtered_headers=filter_header or (),
    )
    if as_json:
        typer.echo(found.model_dump_json(indent=2))
        return
    cut = ", cut short by its budget" if found.cut_short else ""
    typer.echo(
        f"{found.requests} requests in {found.elapsed_s:.1f} s, Schemathesis "
        f"{found.engine_version}{cut}",
        err=True,
    )
    typer.echo(f"Code commit: {found.code_commit or 'not recorded'}", err=True)
    if found.dropped:
        typer.echo(
            f"{found.dropped} failed checks came without their request or response and are not"
            " listed.",
            err=True,
        )
    if found.journal_truncated:
        typer.echo("The stored requests stop at a size limit.", err=True)
    if not found.violations:
        typer.echo("No violation found.", err=True)
    for violation in found.violations:
        typer.echo(
            f"{contract.violation_id(found.id, violation)}  "
            f"{violation.method} {violation.path}  {violation.check}  "
            f"[{violation.response.status_code}] {violation.message.splitlines()[0]}  "
            f"({contract.outcome(violation)})",
            err=True,
        )
    typer.echo(found.id)


@contract_app.command("replay")
def contract_replay(
    violation_id: Annotated[
        str, typer.Argument(help="The Violation's ID, as `contract run` printed it.")
    ],
    allow_local: Annotated[
        bool,
        typer.Option(
            "--allow-local",
            help="Allow replaying to the run's service by URL. It must still resolve to this "
            "machine; it gets GET, HEAD and OPTIONS only.",
        ),
    ] = False,
    as_json: AsJson = False,
) -> None:
    """Send a stored Violation's reproduction again, three times, and run its check each time.
    A sample run's Violation goes to a fresh sample service with the run's defects on. If it
    does not fail every time there, the requests the run had sent before it are sent first."""
    report = contract.replay(
        contract_store(), _uuid(violation_id, "Violation"), allow_local=allow_local
    )
    if as_json:
        typer.echo(report.model_dump_json(indent=2))
        return
    typer.echo(", ".join(report.results), err=True)
    history = report.history_results
    if history is not None:
        typer.echo(f"With its history: {', '.join(history)}", err=True)
    typer.echo(
        contract.counts(report.reproduced, None if history is None else history.count("reproduced"))
    )


@contract_app.command("verdict")
def contract_verdict(
    violation_id: Annotated[
        str, typer.Argument(help="The Violation's ID, from `contract run` or its report.")
    ],
    decision: Annotated[
        Literal["accept", "reject"],
        typer.Argument(
            help="accept: the service is wrong, so it is a defect. reject: the Contract or "
            "the check is wrong."
        ),
    ],
    note: Note = None,
    by: By = None,
) -> None:
    """Record a person's Verdict on a Violation. The latest one counts. Prints its ID."""
    verdict = contract.record_verdict(
        contract_store(),
        _uuid(violation_id, "Violation"),
        decision,
        decided_by=by or getpass.getuser(),
        note=note,
    )
    typer.echo(verdict.id)


@contract_app.command("eval")
def contract_eval(
    holdout: Annotated[
        bool,
        typer.Option("--holdout", help="Run the sealed holdout defects; once per release."),
    ] = False,
    workers: Annotated[
        int, typer.Option(min=1, help="Cases run at a time, each with its own sample service.")
    ] = max(1, (os.cpu_count() or 2) // 2),
    out: Annotated[
        Path | None,
        typer.Option(
            help="New directory to write to. Default: ~/.datafoundry/evaluations/contract-<trace>/."
        ),
    ] = None,
) -> None:
    """Run ticket 308's benchmark on the sample service: each defect alone, with 3 seeds, by
    ContractBreaker and by plain Schemathesis, with the clean service as the control. Writes
    contract_evaluation.json and contract_evaluation.html and prints the JSON's path.

    Needs no app database. Exits 0 whether or not the pass bar is met; the page says which."""
    directory = out or (
        Path.home() / ".datafoundry" / "evaluations" / f"contract-{logs.trace_id_var.get()}"
    )
    if directory.exists():
        raise FileExistsError(f"{directory} already exists; reports are never overwritten.")
    evaluation = contract.evaluate(
        "holdout" if holdout else "development", workers=workers, code_commit=code_commit()
    )
    for criterion in evaluation.criteria:
        typer.echo(
            f"{'pass' if criterion.passed else 'MISS'}  {criterion.name}: {criterion.detail}",
            err=True,
        )
    for sure in evaluation.decisions:
        typer.echo(f"  {sure}", err=True)
    json_path, _ = contract.write_evaluation(evaluation, directory)
    typer.echo(json_path)


@contract_app.command("report")
def contract_report(
    run_id: Annotated[str, typer.Argument(help="A stored ContractRun's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Directory to write to. Default: ~/.datafoundry/reports/<run-id>/."),
    ] = None,
) -> None:
    """Write a ContractRun's report: contract_run.json and the offline page contract_run.html,
    with each Violation, its replays and the requests that reproduce it, then Schemathesis's
    junit.xml and test_contract_run.py kept with the run. Prints each path."""
    found = _uuid(run_id, "ContractRun")
    directory = out or Path.home() / ".datafoundry" / "reports" / str(found)
    for path in contract.write_run_report(
        contract.build_report(contract_store(), found), directory
    ):
        typer.echo(path)


@intent_app.command("compile")
def intent_compile(
    source: Annotated[str, typer.Option(help="The registered DataSource the Intent reads.")],
    file: Annotated[
        Path | None,
        typer.Option(exists=True, dir_okay=False, help="The Intent's written form, in YAML."),
    ] = None,
    request: Annotated[
        str | None,
        typer.Option(help="What you want, in plain English; a local model writes the Intent."),
    ] = None,
    model: Annotated[str, typer.Option(help="The pinned Ollama model for --request.")] = (
        "qwen3:8b"
    ),
    timeout: Annotated[
        float,
        typer.Option(min=1, help="Seconds to wait for the model; its first call loads it."),
    ] = 60.0,
) -> None:
    """Check an Intent against the source's latest snapshot and compile it into a Plan. Prints
    the Plan's Steps, its ID and hash. Every attempt is stored; a refused one exits 1. With
    --file no model is called. With --request a local Ollama model writes the Intent or
    refuses, and the Plan needs your Approval before it runs; when Ollama is down it exits 1
    and stores nothing."""
    if (file is None) == (request is None):
        raise typer.BadParameter("give --file or --request, not both.")
    store = intent_store()
    sources = intent.SchemaArchaeologistSources(adapters())
    trace_id = logs.trace_id_var.get()
    if file is not None:
        written = intent.load_yaml(file.read_text(encoding="utf-8"))
        if written.source != source:
            raise typer.BadParameter(f"the Intent reads {written.source!r}, not {source!r}.")
        attempt = intent.compile_intent(store, sources, written, origin="file", trace_id=trace_id)
    else:
        try:
            found = intent.compile_request(
                store,
                sources,
                intent_model(model, timeout),
                request or "",
                source=source,
                trace_id=trace_id,
            )
        except intent.ModelUnavailableError as error:
            typer.echo(f"Ollama is not reachable or not usable: {error}", err=True)
            raise typer.Exit(1) from None
        invocation = found.invocation
        typer.echo(f"{invocation.model} answered in {invocation.latency_ms} ms.", err=True)
        if found.reason_class:
            typer.echo(f"The model refused ({found.reason_class}): {found.reason}", err=True)
            raise typer.Exit(1)
        if found.attempt is None:
            typer.echo(f"The model's answer is not a usable Intent: {found.miss}.", err=True)
            for issue in found.issues:
                typer.echo(f"  {issue.describe()}", err=True)
            raise typer.Exit(1)
        attempt = found.attempt
    _print_attempt(attempt)
    if attempt.plan is None:
        raise typer.Exit(1)


@intent_app.command("plan")
def intent_plan(
    plan_id: Annotated[str, typer.Argument(help="A stored Plan's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(help="A new directory to write plan.json and the offline plan.html to."),
    ] = None,
) -> None:
    """Print a stored Plan again, or write it as plan.json and plan.html."""
    report = intent.plan_report(intent_store(), _uuid(plan_id, "Plan"))
    if out is None:
        _print_attempt(report.attempt, report.approvals)
        return
    for path in intent.write_plan_report(report, out):
        typer.echo(path)


@intent_app.command("approve")
def intent_approve(
    plan_id: Annotated[str, typer.Argument(help="A stored Plan's ID.")],
    by: Annotated[str | None, typer.Option(help="Who approves. Default: your user name.")] = None,
) -> None:
    """Approve a Plan as it is now: the Approval holds the Plan's hash, so it covers this Plan
    only. A Plan that exports, or that a model produced, runs only once approved."""
    approval = intent.approve_plan(
        intent_store(),
        _uuid(plan_id, "Plan"),
        approved_by=by or getpass.getuser(),
        trace_id=logs.trace_id_var.get(),
    )
    typer.echo(
        f"Approved Plan {approval.plan_id}, SHA-256 {approval.plan_hash[:12]}, "
        f"by {approval.approved_by}.",
        err=True,
    )
    typer.echo(approval.id)


@intent_app.command("run")
def intent_run(
    plan_id: Annotated[str, typer.Argument(help="A stored Plan's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Where the Plan's exports go, each into a new folder of its own."),
    ] = None,
    memory_limit: Annotated[str, typer.Option(help="DuckDB's memory limit.")] = "1GB",
    timeout: Annotated[float, typer.Option(min=0.1, help="Seconds.")] = 60.0,
    max_rows: Annotated[int, typer.Option(min=1, help="Most rows any Step may make.")] = (
        1_000_000
    ),
) -> None:
    """Run a Plan on in-memory DuckDB with its source attached read-only. Prints the result's
    first rows, the run folder and the PlanRun's ID; a failed run exits 1."""
    store = intent_store()
    found = _uuid(plan_id, "Plan")
    attempt = intent.plan_report(store, found).attempt
    sa_adapters = adapters()
    password = (
        _password(api.readable_source(sa_adapters, attempt.plan.source)) if attempt.plan else None
    )
    run, outcome = intent.run(
        store,
        intent.SchemaArchaeologistSources(sa_adapters),
        found,
        password=password,
        trace_id=logs.trace_id_var.get(),
        code_commit=code_commit(),
        out=out,
        limits=intent.Limits(memory_limit=memory_limit, timeout_s=timeout, max_rows=max_rows),
        runs_root=intent.RUNS_ROOT,
    )
    if outcome.succeeded:
        if outcome.result_columns:
            rows = [dict(zip(outcome.result_columns, row, strict=True)) for row in outcome.preview]
            _print_rows(
                [{k: "" if v is None else v for k, v in row.items()} for row in rows], False
            )
            typer.echo(f"{run.result_rows} rows; the first {len(rows)} shown.", err=True)
        for folder in run.exports:
            typer.echo(f"Exported {folder}", err=True)
    else:
        typer.echo(f"Failed at {run.failed_step}: {run.failure_class}. {outcome.message}", err=True)
    typer.echo(f"Run folder {run.run_folder}", err=True)
    typer.echo(f"Code commit: {run.code_commit or 'not recorded'}", err=True)
    typer.echo(run.id)
    if not outcome.succeeded:
        raise typer.Exit(1)


@intent_app.command("eval")
def intent_eval(
    reference: Annotated[
        bool,
        typer.Option(
            "--reference",
            help="Run the ceiling: every reference Intent compiled and run twice, no model.",
        ),
    ] = False,
    holdout: Annotated[
        bool, typer.Option("--holdout", help="Use the sealed holdout cases; once per release.")
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option(
            help="New directory to write to. Default: ~/.datafoundry/evaluations/intent-<trace>/."
        ),
    ] = None,
    sqlite: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="A SQLite copy of Northwind (tables in `main`) instead of the server.",
        ),
    ] = None,
    sqlite_chinook: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="With --holdout and --sqlite: a SQLite copy of Chinook, its second database.",
        ),
    ] = None,
    model: Annotated[str, typer.Option(help="The pinned Ollama model to score.")] = "qwen3:8b",
    timeout: Annotated[float, typer.Option(min=1, help="Seconds to wait for each answer.")] = 60.0,
) -> None:
    """Run ticket 409's evaluation on Northwind, built on the PostgreSQL server at
    DATAFOUNDRY_BENCHMARK_DATABASE_URL or read from --sqlite. The holdout is over Northwind
    and Chinook, scored as one set. With --reference, the ceiling
    only, no model. Without it, every case's Request through the local model, scored against
    the ceiling, beside the text-to-SQL baseline, whose SQL for a compile case is run under
    ADR 0019's guards on an in-memory copy attached read-only; it needs Ollama and
    exits 1, writing nothing, when Ollama is down. Writes intent_evaluation.json and
    intent_evaluation.html and prints the JSON's path. Exits 1 when the pass bar is missed.
    Needs no app database."""
    directory = out or (
        Path.home() / ".datafoundry" / "evaluations" / f"intent-{logs.trace_id_var.get()}"
    )
    if directory.exists():
        raise FileExistsError(f"{directory} already exists; reports are never overwritten.")
    if (sqlite_chinook is not None) != (holdout and sqlite is not None):
        raise api.CatalogError("Give --sqlite-chinook with --holdout and --sqlite, and only then.")
    northwind = _intent_database("northwind", sqlite)
    chinook = _intent_database("chinook", sqlite_chinook) if holdout else None
    evaluation: intent.ReferenceEvaluation | intent.FrontEndEvaluation
    commit = code_commit()
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch) / "work"
        if reference:
            evaluation = intent.evaluate_reference(
                northwind.url,
                northwind.password,
                work / "northwind",
                case_set="holdout" if chinook else "development",
                schema=northwind.schema,
                code_commit=commit,
            )
            if chinook:
                second = intent.evaluate_reference(
                    chinook.url,
                    chinook.password,
                    work / "chinook",
                    case_set="holdout_chinook",
                    schema=chinook.schema,
                )
                both = evaluation.results + second.results
                evaluation = evaluation.model_copy(update={"results": both})
        else:
            try:
                asked = intent_model(model, timeout)
                if chinook:
                    evaluation = intent.evaluate_holdout(
                        northwind, chinook, work, asked, code_commit=commit
                    )
                else:
                    evaluation = intent.evaluate_front_end(
                        northwind.url,
                        northwind.password,
                        work,
                        asked,
                        schema=northwind.schema,
                        code_commit=commit,
                    )
            except intent.ModelUnavailableError as error:
                typer.echo(f"Ollama is not reachable or not usable: {error}", err=True)
                raise typer.Exit(1) from None
    ceiling = (
        evaluation.results
        if isinstance(evaluation, intent.ReferenceEvaluation)
        else evaluation.ceiling
    )
    for result in ceiling:
        if not result.passed:
            typer.echo(f"MISS  {result.id}: {result.failure or result.issues}", err=True)
    passed = sum(result.passed for result in ceiling)
    typer.echo(f"{passed} of {len(ceiling)} references pass the ceiling.", err=True)
    if isinstance(evaluation, intent.FrontEndEvaluation):
        for bar in evaluation.bars:
            mark = "PASS" if bar.passed else "MISS"
            typer.echo(f"{mark}  {bar.name}: {bar.value} (target {bar.target})", err=True)
        for sure in evaluation.decisions:
            typer.echo(f"  {sure}", err=True)
    json_path, _ = intent.write_evaluation(evaluation, directory)
    typer.echo(json_path)
    if not evaluation.passed:
        raise typer.Exit(1)


def _intent_database(name: str, sqlite: Path | None) -> intent.Database:
    """A benchmark for `intent eval`: the SQLite copy given, or built on the benchmark server."""
    if sqlite is not None:
        return intent.Database(f"sqlite:///{sqlite.resolve().as_posix()}", None, "main")
    server = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if not server:
        raise api.CatalogError(
            "Set DATAFOUNDRY_BENCHMARK_DATABASE_URL to a PostgreSQL server, or give --sqlite."
        )
    prepared = api.prepare_postgres(api.load_benchmark(name), server)
    # Chinook is built from SQLite, so its tables are in `main` there too.
    schema = "main" if name == "chinook" else "public"
    return intent.Database(prepared.source.url, prepared.password, schema)


@intent_app.command("report")
def intent_report(
    run_id: Annotated[str, typer.Argument(help="A stored PlanRun's ID.")],
    out: Annotated[
        Path | None,
        typer.Option(help="A new directory. Default: ~/.datafoundry/reports/<run-id>/."),
    ] = None,
) -> None:
    """Write a PlanRun's report: plan_run.json and the offline page plan_run.html, with the
    Plan, its Approval, the outcome and the result's columns, row count and hash, and the
    run's OpenLineage events, openlineage.jsonl, for `autopsy ingest`. It holds no
    rows: those are in the run folder."""
    found = _uuid(run_id, "PlanRun")
    directory = out or Path.home() / ".datafoundry" / "reports" / str(found)
    for path in intent.write_run_report(intent.run_report(intent_store(), found), directory):
        typer.echo(path)


def _print_attempt(
    attempt: intent.PlanAttempt, approvals: tuple[intent.Approval, ...] = ()
) -> None:
    if attempt.plan is not None:
        typer.echo(f"Plan {attempt.id}, SHA-256 {attempt.plan_hash}")
    else:
        typer.echo(f"Refused attempt {attempt.id}")
    for line in intent.plan_lines(attempt, approvals):
        typer.echo(line)


@app.command("status")
def status(as_json: AsJson = False) -> None:
    """Show what is configured, each source with the claims that wait for a Verdict in its latest
    run, and the ten latest executions of any module. Never prints a password or a URL."""
    database = "set" if os.environ.get("DATAFOUNDRY_DATABASE_URL") else "not set"
    file = None if database == "set" else str(state_file())
    every = _every_state()
    found = rows.overview(*every)
    variables = {s.name: s.password_env for s in api.list_sources(every[0])}
    for row in found["sources"]:
        variable = variables[str(row["name"])]
        row["password"] = (
            "none needed" if not variable else "set" if os.environ.get(variable) else "not set"
        )
    if as_json:
        typer.echo(json.dumps({"app_database": database, "state_file": file, **found}, indent=2))
        return
    typer.echo(f"App database: {database}.", err=True)
    if file:
        typer.echo(
            f"Schema Archaeologist's state: {file}. The other modules need PostgreSQL"
            " (DATAFOUNDRY_DATABASE_URL).",
            err=True,
        )
    for title, table in (("Sources", found["sources"]), ("Latest work", found["executions"])):
        typer.echo(f"\n{title}")
        shown = [{k: "-" if v is None else v for k, v in row.items()} for row in table]
        _print_rows(shown, as_json=False)
        if not table:
            typer.echo("none")


@storage_app.command("list")
def storage_list(as_json: AsJson = False) -> None:
    """List what DataFoundry keeps on this machine, with its size, except a PostgreSQL app
    database. `state` is the local app state and `state copies` were saved before its upgrades.
    `left over` is what a crash left in the temporary folder."""
    home = Path.home() / ".datafoundry"
    temporary = Path(tempfile.gettempdir())
    state = state_file()
    kept = [
        ("state", state, [Path(f"{state}{end}") for end in ("", "-wal", "-shm")]),
        ("state copies", state.with_name("state-v*.db"), api.state_copies(state)),
        ("benchmarks", api.benchmark_dir(), [api.benchmark_dir()]),
        ("logs", logs.log_dir(), [logs.log_dir()]),
        *(
            (name, home / name, [home / name])
            for name in ("reports", "evaluations", "datasets", "intent-runs")
        ),
        ("left over", temporary / "datafoundry-*", sorted(temporary.glob("datafoundry-*"))),
    ]
    listed: list[dict[str, object]] = []
    for name, where, paths in kept:
        found = [f for path in paths for f in _files(path)]
        listed.append(
            {
                "what": name,
                "files": len(found),
                "megabytes": round(sum(f.stat().st_size for f in found) / 1e6, 1),
                "path": str(where),
            }
        )
    _print_rows(listed, as_json)


@storage_app.command("clear")
def storage_clear(
    what: Annotated[
        Literal["benchmarks", "logs"],
        typer.Argument(
            help="`benchmarks`: the prepared public benchmark databases, which `eval` makes again"
            " without a download. Downloads and holdouts stay. `logs`: the JSONL logs."
        ),
    ],
    older_than: Annotated[
        int, typer.Option(min=1, help="Only what has not changed for this many days.")
    ] = 30,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask before deleting.")] = False,
) -> None:
    """Delete old files for good, after listing them and asking. Never touches the app database,
    the local app state, a report, a dataset or a holdout."""
    candidates = (
        api.rebuildable() if what == "benchmarks" else sorted(logs.log_dir().glob("*.jsonl"))
    )
    limit = time.time() - older_than * 86_400
    old: list[tuple[Path, int]] = []
    for path in candidates:
        stats = [f.stat() for f in _files(path)]
        if max((s.st_mtime for s in stats), default=path.stat().st_mtime) < limit:
            old.append((path, sum(s.st_size for s in stats)))
    if not old:
        typer.echo(f"No {what} older than {older_than} days.", err=True)
        return
    for path, size in old:
        typer.echo(f"{size / 1e6:10.1f} MB  {path}")
    total = sum(size for _, size in old) / 1e6
    if not yes:
        typer.confirm(f"Delete these {len(old)} ({total:.1f} MB) for good?", abort=True, err=True)
    for path, _ in old:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    typer.echo(f"Deleted {len(old)}, {total:.1f} MB.", err=True)


def _files(path: Path) -> list[Path]:
    """`path` itself when it is a file, or every file under it. Links are not followed."""
    if path.is_file():
        return [path]
    return [Path(folder) / f for folder, _, names in os.walk(path) for f in names]


@app.command("demo")
def demo(
    port: Annotated[int, typer.Option(min=1, max=65535, help="The port on 127.0.0.1.")] = 8000,
    browser: Annotated[
        bool, typer.Option("--browser/--no-browser", help="Open the page in the browser.")
    ] = True,
) -> None:
    """Analyze a bundled copy of the Chinook sample database and open the page on the result.
    Needs no app database, model server or download. Everything is kept in memory: Ctrl+C ends
    the demo and forgets its Verdicts."""
    page = _WEB.resolve()
    if not (page / "index.html").is_file():
        raise FileNotFoundError(f"No built page in {page}: run npm ci and npm run build there.")
    with tempfile.TemporaryDirectory(prefix="datafoundry-demo-") as scratch:
        copy = Path(scratch) / "chinook.db"
        copy.write_bytes((files("datafoundry_cli") / "demo" / "chinook.db").read_bytes())
        state = api.in_memory()
        source = api.add_source(state, name="chinook", url=f"sqlite:///{copy.as_posix()}")
        api.take_snapshot(state, source, None)
        # The model that never trained on Chinook: the shipped one has seen its answers.
        shipped = Path(str(files("schema_archaeologist") / "scoring_models"))
        fold = shipped / f"sa-model-{api.load_model()[0].version}-without-chinook.json"
        model, sha256 = api.load_model(fold)
        config = api.RunConfig(model=model, model_sha256=sha256)
        trace_id = logs.trace_id_var.get()
        run = api.analyze(
            state, source, None, trace_id=trace_id, config=config, code_commit=code_commit()
        )
        web = server.create_app(
            state,
            mirage.in_memory(),
            autopsy.in_memory(),
            intent.in_memory(),
            contract.in_memory(),
            page,
        )
        url = f"http://{server.HOST}:{port}/"
        typer.echo(
            "Chinook, a sample music shop, with its declared keys removed: DataFoundry had to infer"
            f" them.\n1. Open {url}#review/{run.id}\n2. Accept a Relationship.\n"
            "3. Open Exported schema on that page to see it in the diagram's text.\n"
            "Ctrl+C ends the demo. Nothing is saved.",
            err=True,
        )
        if browser:
            # After the server has started; the page's own retry covers a slow start.
            opening = threading.Timer(1.5, webbrowser.open, [url])
            opening.daemon = True
            opening.start()
        server.serve(web, port=port)


@app.command("serve")
def serve(
    port: Annotated[int, typer.Option(min=1, max=65535, help="The port on 127.0.0.1.")] = 8000,
    web: Annotated[
        Path | None,
        typer.Option(
            help="The built page, served at / if present; by default apps/web/dist in this"
            " checkout (npm run build in apps/web). Its scripts run with the Verdict token."
        ),
    ] = None,
) -> None:
    """Serve the HTTP API, and the built page at /, on 127.0.0.1 until Ctrl+C. It has no
    authentication, so it never listens on another address and answers only this machine
    (ticket 019). Only the page holds the token a Verdict needs (issue #213)."""
    web = (web or _WEB).resolve()  # never a folder that happens to sit under the working one
    page = web if (web / "index.html").is_file() else None
    if page is None:
        typer.echo(f"No built page in {web}: serving the API only, so no Verdicts.", err=True)
    else:
        typer.echo(f"Serving the page in {web}", err=True)
    app = server.create_app(*_every_state(), page)
    typer.echo(f"http://{server.HOST}:{port}/", err=True)
    server.serve(app, port=port)


# apps/web/dist in the checkout this CLI runs from: apps/cli/src/datafoundry_cli/main.py.
_WEB = Path(__file__).resolve().parents[4] / "apps" / "web" / "dist"
_PRIVACY_WARNINGS = {
    "exact_copy": "generated rows copy source rows",
    "dcr_share": "generated rows sit closer to the fitted rows than to the held-out rows",
    "rare_label": "labels seen in fewer than {k} source rows carry over",
}
_DP_LIMITS = (
    "The dp generator is an experiment (ADR 0013): its epsilon covers the noisy value shares"
    " and rank correlations of the modelled columns, per table. Value sets (labels and columns"
    " with at most 50 distinct values), ranges, decimal places, row counts, keys, links, the"
    " shapes of random text and the record are not covered. Each dp generation from the same"
    " source spends epsilon again."
)


def _password(source: api.DataSource) -> str | None:
    """Only the CLI reads configuration, including each source's password variable."""
    return _env_password(source.password_env)


def _env_password(name: str | None) -> str | None:
    if not name:
        return None
    password = os.environ.get(name)
    if password is None:
        raise api.CatalogError(f"Set the environment variable {name} to the password.")
    return password


def _print_rows(rows: list[dict[str, object]], as_json: bool) -> None:
    """Print rows as a JSON array, or as a table under a header when there are any. A cell
    with control or bidi characters, such as a node id from an OpenLineage producer, is printed
    as its escaped repr."""
    if as_json:
        typer.echo(json.dumps(rows, indent=2))
        return
    cells = ([_shown(str(v)) for v in row.values()] for row in rows)
    table = [list(rows[0]), *cells] if rows else []
    widths = [max(map(len, column)) for column in zip(*table, strict=True)]
    for line in table:
        typer.echo("  ".join(c.ljust(w) for c, w in zip(line, widths, strict=True)).rstrip())


def _snapshot_id(value: str) -> uuid.UUID:
    return _uuid(value, "snapshot")


def _shown(text: str) -> str:
    """A name from an OpenLineage producer, with control and bidi characters escaped."""
    return text if text.isprintable() else repr(text)


def _uuid(value: str, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise typer.BadParameter(f"{value!r} is not a {what} ID.") from None


def _command_name(args: Sequence[str]) -> str:
    """The subcommand path, such as `snapshot diff`, or `unknown`. Only names from `COMMANDS`
    are returned: argv may hold a URL or password, and this name goes in logs and file names."""
    words = [arg for arg in args if not arg.startswith("-")]
    if not words:
        return ""
    return COMMANDS.get(tuple(words[:2])) or COMMANDS.get(tuple(words[:1]), "unknown")


def run(args: Sequence[str] | None = None) -> int:
    """Run one invocation under a fresh trace ID, bracketed by command events."""
    args = list(sys.argv[1:] if args is None else args)
    command = _command_name(args)
    if not command or {"--help", "--version"} & set(args):
        return _invoke(args)

    trace_id = uuid.uuid4().hex
    verbose = bool({"-v", "--verbose"} & set(args))
    with logs.configured(command, trace_id, verbose=verbose):
        logger.debug(
            "Started %s",
            command,
            extra={
                "event": "command.started",
                "schema_version": 1,
                "command": command,
                "datafoundry_version": version("datafoundry-cli"),
                "python_version": platform.python_version(),
                "platform": platform.platform(),
            },
        )
        started = time.perf_counter()
        try:
            exit_code = _invoke(args)
        except Exception as error:
            typer.echo(f"Error: {error}", err=True)
            logger.debug(
                "Failed %s",
                command,
                exc_info=True,
                extra={
                    "event": "command.failed",
                    "error_class": type(error).__name__,
                    "error_message": str(error),
                },
            )
            return 1
        logger.debug(
            "Completed %s",
            command,
            extra={
                "event": "command.completed",
                "duration_ms": round((time.perf_counter() - started) * 1000),
                "exit_code": exit_code,
            },
        )
        return exit_code


def _invoke(args: list[str]) -> int:
    """Typer prints usage errors and exits; any other exception reaches `run`."""
    try:
        app(args, prog_name="datafoundry")
    except SystemExit as done:
        return done.code if isinstance(done.code, int) else 1
    return 0


def entrypoint() -> None:
    sys.exit(run())
