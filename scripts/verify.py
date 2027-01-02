"""End-to-end verification for DataFoundry, as described in docs/VERIFICATION.md.

Run from the repo root:

    uv run python scripts/verify.py                 # every stage
    uv run python scripts/verify.py --stage eval    # one stage; repeat --stage for more

Stages: static, tests, benchmark, eval, e2e, report-html, verdict, engine-parity, dirty. The
`tests`, `benchmark`, `eval`, `e2e`, `verdict`, `engine-parity` and `dirty` stages use
PostgreSQL at DATAFOUNDRY_TEST_DATABASE_URL (or --postgres-url): the URL of a server's
maintenance database, such as .../postgres. `e2e` and `verdict` each create a scratch database
named datafoundry_verify_<random>, migrate it, use it and drop it. `benchmark`, `eval`,
`engine-parity` and `dirty` build (once) and reuse a database per PostgreSQL benchmark,
datafoundry_bench_<name>_<hash>, and a dirty variant of each,
datafoundry_bench_<name>_dirty_<hash>. They never touch any other database. Without a URL,
`eval` runs Chinook and TPC-H on SQLite, and the PostgreSQL-only parts are reported as SKIP.

Results print as they run and are written to verification-results/ (git-ignored) as
<UTC time>.md, <UTC time>.json and <UTC time>.html; the HTML page also charts earlier runs.
Edit EXPECTED below when a deliberate change moves a number.
"""

import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import psycopg
import verify_report
from sqlalchemy.engine import make_url

from schema_archaeologist import api

ROOT = Path(__file__).resolve().parent.parent
STAGES = (
    "static",
    "tests",
    "benchmark",
    "eval",
    "e2e",
    "report-html",
    "verdict",
    "engine-parity",
    "dirty",
)

# What a correct build produces today. These are regression guards, not the evaluation pass
# bar (docs/EVALUATION_STRATEGY.md): change them on purpose, in the same pull request.
EXPECTED: dict[str, Any] = {
    # `analyze` on stripped TPC-H SF0.01 with the shipped model, trained on all six benchmarks.
    "e2e_keys": 7,
    "e2e_relationships": 10,
    # no Key on one table, the dead column orders.o_shippriority (always 0), and five denormalized
    # column groups (issue #39)
    "e2e_findings": 7,
    "e2e_model_kind": "trained",
    # `eval`: one leave-one-database-out fold per database. Every benchmark on PostgreSQL;
    # Chinook and TPC-H on SQLite when no PostgreSQL URL is given.
    "eval_databases": ["adventureworks", "chinook", "employees", "northwind", "pagila", "tpch"],
    "eval_databases_sqlite": ["chinook", "tpch"],
    # Guards a little below today's numbers (docs/EVALUATION_STRATEGY.md), per engine.
    "eval_min_pooled_relationship_precision": {"postgresql": 0.9, "sqlite": 0.9},
    "eval_min_pooled_key_recall": {"postgresql": 0.78, "sqlite": 0.85},
    "eval_max_ece": {"postgresql": 0.05, "sqlite": 0.15},
    "eval_pass_bar_checks": 7,
    # The ablation leaves out each of the 12 Relationship and 10 Key features once.
    "eval_ablation_rows": 22,
    # `dirty`: `eval` on two PostgreSQL benchmarks with their dirty variants.
    "dirty_databases": ["chinook", "northwind"],
}


@dataclass
class Result:
    stage: str
    name: str
    status: str  # PASS, FAIL or SKIP
    detail: str = ""


@dataclass
class Verifier:
    postgres_url: str | None
    results: list[Result] = field(default_factory=list)
    timings: dict[str, float] = field(default_factory=dict)

    def record(self, stage: str, name: str, ok: bool | None, detail: str = "") -> bool:
        status = "SKIP" if ok is None else "PASS" if ok else "FAIL"
        self.results.append(Result(stage, name, status, detail))
        print(f"[{status}] {stage}: {name}" + (f" ({detail})" if detail else ""), flush=True)
        return bool(ok)

    def command(
        self,
        stage: str,
        name: str,
        args: list[str],
        env: dict[str, str] | None = None,
        expect_exit: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        """Run `uv run <args>`; record PASS when it exits with `expect_exit`."""
        completed = subprocess.run(  # noqa: S603 - fixed argument lists, no shell
            ["uv", "run", *args],  # noqa: S607
            cwd=ROOT,
            env={**os.environ, **(env or {})},
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        tail = (completed.stdout + completed.stderr).strip().splitlines()[-1:] or [""]
        self.record(
            stage,
            name,
            completed.returncode == expect_exit,
            f"exit {completed.returncode}: {tail[0][:160]}",
        )
        return completed


def static(v: Verifier) -> None:
    v.command("static", "ruff check", ["ruff", "check"])
    v.command("static", "ruff format --check", ["ruff", "format", "--check"])
    v.command("static", "lint-imports (module boundaries)", ["lint-imports"])
    v.command("static", "mypy --strict", ["mypy"])


def tests(v: Verifier) -> None:
    env = {"DATAFOUNDRY_TEST_DATABASE_URL": v.postgres_url} if v.postgres_url else {}
    done = v.command(
        "tests", "pytest (default suite)", ["pytest", "-q", "-rs", "-p", "no:cacheprovider"], env
    )
    # By reason: the MySQL and optional-dependency tests may skip without a PostgreSQL one doing so.
    skipped = "DATAFOUNDRY_TEST_DATABASE_URL is not set" in done.stdout
    v.record(
        "tests",
        "PostgreSQL tests ran, none skipped",
        None if not v.postgres_url else not skipped,
        "no PostgreSQL URL given" if not v.postgres_url else "",
    )


def _benchmark_env(v: Verifier) -> dict[str, str]:
    return {"DATAFOUNDRY_BENCHMARK_DATABASE_URL": v.postgres_url} if v.postgres_url else {}


def benchmark(v: Verifier) -> None:
    done = v.command(
        "benchmark",
        "pytest -m benchmark (ground truth holds on each download, LODO on Chinook and TPC-H)",
        ["pytest", "-m", "benchmark", "-q", "-p", "no:cacheprovider"],
        _benchmark_env(v),
    )
    skipped = "skipped" in done.stdout.splitlines()[-1] if done.stdout else False
    v.record(
        "benchmark",
        "PostgreSQL benchmarks ran, none skipped",
        None if not v.postgres_url else not skipped,
        "no PostgreSQL URL given" if not v.postgres_url else "",
    )


def _datafoundry(
    v: Verifier, stage: str, name: str, args: list[str], env: dict[str, str], expect_exit: int = 0
) -> str:
    return v.command(stage, name, ["datafoundry", *args], env, expect_exit).stdout.strip()


def evaluation(v: Verifier, work: Path) -> None:
    env = {"DATAFOUNDRY_LOG_DIR": str(work / "eval-logs"), **_benchmark_env(v)}
    out = work / "evaluation"
    if v.postgres_url:
        expected, chosen = EXPECTED["eval_databases"], ["--engine", "postgresql"]
    else:
        expected = EXPECTED["eval_databases_sqlite"]
        chosen = ["--engine", "sqlite", *(a for n in expected for a in ("--benchmark", n))]
    path = _datafoundry(
        v, "eval", f"datafoundry eval {' '.join(chosen)}", ["eval", *chosen, "--out", str(out)], env
    )
    if not path or not Path(path).is_file():
        v.record("eval", "evaluation.json written", False, "no report path printed")
        return
    report = json.loads(Path(path).read_text("utf-8"))
    names = [d["database"] for d in report["databases"]]
    v.record("eval", "one fold per database", names == expected, str(names))
    engines = {d["engine"] for d in report["databases"]}
    v.record("eval", "every database on the chosen engine", engines == {chosen[1]}, str(engines))
    for database, model in report["fold_models"].items():
        trained = [t["database"] for t in model["trained_on"]]
        v.record(
            "eval",
            f"fold model for {database} not trained on it",
            database not in trained and bool(trained),
            f"trained on {trained}",
        )
    files = sorted(p.name for p in out.glob("sa-model-*-without-*.json"))
    v.record("eval", "fold model files written", len(files) == len(names), ", ".join(files))
    shipped = out / f"sa-model-{report['algorithm_version']}.json"
    trained = (
        [t["database"] for t in json.loads(shipped.read_text("utf-8"))["trained_on"]]
        if shipped.is_file()
        else []
    )
    v.record(
        "eval",
        "the model a release ships is written, trained on every database",
        trained == names
        and report["model"]["trained_on"] == json.loads(shipped.read_text("utf-8"))["trained_on"],
        f"trained on {trained}",
    )
    check_offline(v, "eval", Path(path), Path(path).with_name("evaluation.html"), "evaluation-data")
    precision = report["pooled_relationships"]["precision"]
    v.record(
        "eval",
        "pooled Relationship precision",
        precision >= EXPECTED["eval_min_pooled_relationship_precision"][chosen[1]],
        f"{precision:.3f}",
    )
    recall = report["pooled_keys"]["recall"]
    v.record(
        "eval",
        "pooled Key recall",
        recall >= EXPECTED["eval_min_pooled_key_recall"][chosen[1]],
        f"{recall:.3f}",
    )
    ece = report["calibration"]["ece"]
    v.record("eval", "ECE", ece <= EXPECTED["eval_max_ece"][chosen[1]], f"{ece:.3f}")
    checks = report["pass_bar"]
    v.record(
        "eval",
        "pass bar has every check, `passed` agrees with them",
        len(checks) == EXPECTED["eval_pass_bar_checks"]
        and report["passed"] == all(c["passed"] for c in checks),
        "; ".join(f"{c['name']} {'ok' if c['passed'] else 'MISS'}" for c in checks),
    )
    ablation = report["ablation"]
    v.record(
        "eval",
        "ablation leaves out each feature once, with deltas against the full model",
        len({(a["model"], a["feature"]) for a in ablation}) == EXPECTED["eval_ablation_rows"]
        and all(
            abs(
                a["relationship_f1"]
                - a["delta_relationship_f1"]
                - report["pooled_relationships"]["f1"]
            )
            < 1e-9
            and abs(a["ece"] - a["delta_ece"] - report["calibration"]["ece"]) < 1e-9
            for a in ablation
        ),
        f"{len(ablation)} rows",
    )
    variants = [d["database"] for d in report["dirty"]]
    v.record(
        "eval",
        "a dirty variant per database on PostgreSQL, none on SQLite",
        variants == (expected if chosen[1] == "postgresql" else []),
        str(variants),
    )
    (log,) = (work / "eval-logs").glob("*-eval-*.jsonl") or [None]
    lines = [json.loads(line) for line in log.read_text("utf-8").splitlines()] if log else []
    events = {line.get("event") for line in lines}
    v.record(
        "eval",
        "log has eval.fold.completed and eval.completed under one trace ID",
        {"eval.fold.completed", "eval.completed"} <= events
        and {line["trace_id"] for line in lines} == {report["trace_id"]},
        f"{len(lines)} lines",
    )
    _datafoundry(
        v,
        "eval",
        "datafoundry eval refuses to overwrite a report directory",
        ["eval", *chosen, "--out", str(out)],
        env,
        1,
    )


def engine_parity(v: Verifier) -> None:
    """Chinook on SQLite, DuckDB and Parquet, and Northwind on PostgreSQL and on its SQLite copy:
    identical Keys and Relationships."""
    chinook = api.load_benchmark("chinook")
    _parity(v, "Chinook", api.file_parity(chinook, api.prepare_benchmark(chinook)))
    if not v.postgres_url:
        v.record("engine-parity", "Northwind on PostgreSQL and SQLite", None, "no URL")
        return
    _parity(v, "Northwind", api.engine_parity("northwind", server_url=v.postgres_url))


def _parity(v: Verifier, name: str, parity: api.Parity) -> None:
    first, *others = parity.claims
    baseline = set(parity.claims[first])
    differences = "; ".join(
        f"only {first} {sorted(baseline - set(parity.claims[e]))[:3]}, "
        f"only {e} {sorted(set(parity.claims[e]) - baseline)[:3]}"
        for e in others
    )
    v.record(
        "engine-parity",
        f"{name}: identical Keys and Relationships on {', '.join(parity.claims)}",
        parity.identical,
        f"{len(baseline)} claims" if parity.identical else differences,
    )
    v.record(
        "engine-parity",
        f"{name} selects at least one Key and one Relationship",
        any(c.startswith("key ") for c in baseline)
        and any(c.startswith("relationship ") for c in baseline),
        f"{len(baseline)} claims",
    )


def dirty(v: Verifier, work: Path) -> None:
    """Dirty variants through `datafoundry eval`: what was injected, and what the run found."""
    if not v.postgres_url:
        v.record("dirty", "dirty variants on PostgreSQL", None, "no URL")
        return
    names = EXPECTED["dirty_databases"]
    out = work / "dirty"
    path = _datafoundry(
        v,
        "dirty",
        f"datafoundry eval on {' and '.join(names)}",
        [
            "eval",
            "--engine",
            "postgresql",
            *(a for n in names for a in ("--benchmark", n)),
            "--out",
            str(out),
        ],
        _benchmark_env(v),
    )
    if not path or not Path(path).is_file():
        v.record("dirty", "evaluation.json written", False, "no report path printed")
        return
    report = json.loads(Path(path).read_text("utf-8"))
    results = report["dirty"]
    v.record("dirty", "a dirty variant per database", [d["database"] for d in results] == names)
    for result in results:
        manifest = result["manifest"]
        injections = [*manifest["orphaned"], manifest["violated"]]
        name = result["database"]
        v.record(
            "dirty",
            f"{name}: orphans in 1-5% of rows of a recorded subset, and one violated declaration",
            bool(manifest["orphaned"])
            and manifest["violated"] is not None
            and all(
                0.01 <= i["rate"] <= 0.05 and 1 <= i["rows"] <= 0.05 * i["non_null"]
                for i in injections
            ),
            ", ".join(f"{i['rows']}/{i['non_null']} rows" for i in injections),
        )
        v.record(
            "dirty",
            f"{name}: the violated declaration is reported as a Finding",
            result["violated_declaration_found"],
        )
        injected = {_relationship(i["relationship"]) for i in injections}
        dirt = [m for m in result["misses"] if m["failure_class"] == "dirty data"]
        v.record(
            "dirty",
            f"{name}: every dirty-data miss is an injected Relationship",
            all(m["error"] == "false negative" and m["subject"] in injected for m in dirt),
            f"{len(dirt)} dirty-data misses",
        )
        orphans = result["orphan_findings"]
        v.record(
            "dirty",
            f"{name}: orphaned-values Findings scored against the orphaned set",
            orphans["true_positives"] + orphans["false_negatives"] == len(manifest["orphaned"]),
            f"precision {orphans['precision']:.2f}, recall {orphans['recall']:.2f}",
        )
        dead = result["dead_column_findings"]
        v.record(
            "dirty",
            f"{name}: dead-column Findings scored against the injected column",
            dead["true_positives"] + dead["false_negatives"] == (1 if manifest["dead"] else 0),
            f"precision {dead['precision']:.2f}, recall {dead['recall']:.2f}",
        )
    clean = {d["database"]: d["relationships"]["recall"] for d in report["databases"]}
    pooled = report["pooled_dirty_relationships"]
    v.record(
        "dirty",
        "Relationship recall under dirt is reported beside clean recall",
        pooled is not None,
        f"dirty {pooled['recall']:.2f}; clean "
        + ", ".join(f"{k} {r:.2f}" for k, r in clean.items())
        if pooled
        else "",
    )


def _relationship(r: dict[str, Any]) -> str:
    """How a Miss describes a Relationship."""
    return (
        f"{r['from_asset']} ({', '.join(r['from_columns'])}) -> "
        f"{r['to_asset']} ({', '.join(r['to_columns'])})"
    )


def _psycopg_url(url: str, database: str) -> str:
    return (
        make_url(url)
        .set(drivername="postgresql", database=database)
        .render_as_string(hide_password=False)
    )


@contextmanager
def scratch_database(v: Verifier, stage: str) -> Iterator[str]:
    """A new database datafoundry_verify_<random>, migrated to head, dropped afterwards."""
    assert v.postgres_url
    url = make_url(v.postgres_url)
    scratch = f"datafoundry_verify_{secrets.token_hex(4)}"
    admin = _psycopg_url(v.postgres_url, url.database or "postgres")
    with psycopg.connect(admin, autocommit=True) as connection:
        connection.execute(f'CREATE DATABASE "{scratch}"')
    v.record(stage, "scratch database created", True, scratch)
    database_url = url.set(database=scratch).render_as_string(hide_password=False)
    try:
        v.command(
            stage,
            "alembic upgrade head (scratch database only)",
            ["alembic", "upgrade", "head"],
            {"DATAFOUNDRY_DATABASE_URL": database_url},
        )
        yield database_url
    finally:
        with psycopg.connect(admin, autocommit=True) as connection:
            connection.execute(f'DROP DATABASE "{scratch}" WITH (FORCE)')
        v.record(stage, "scratch database dropped", True, scratch)


def e2e(v: Verifier, work: Path) -> None:
    if not v.postgres_url:
        v.record("e2e", "analyze TPC-H end to end on a scratch database", None, "no PostgreSQL URL")
        return
    with scratch_database(v, "e2e") as database_url:
        _e2e_steps(v, work, database_url)


def _e2e_steps(v: Verifier, work: Path, database_url: str) -> None:
    logs = work / "e2e-logs"
    env = {"DATAFOUNDRY_DATABASE_URL": database_url, "DATAFOUNDRY_LOG_DIR": str(logs)}
    stripped = v.command(
        "e2e",
        "prepare stripped TPC-H SF0.01",
        [
            "python",
            "-c",
            "from schema_archaeologist.evaluation import benchmarks as b;"
            "print(b.prepare(b.load_benchmark('tpch')))",
        ],
    ).stdout.strip()
    source_url = f"sqlite:///{Path(stripped).as_posix()}"
    _datafoundry(v, "e2e", "source add", ["source", "add", "tpch", source_url], env)
    _datafoundry(
        v,
        "e2e",
        "source add refuses a duplicate name",
        ["source", "add", "tpch", source_url],
        env,
        1,
    )
    first = _datafoundry(v, "e2e", "snapshot take", ["snapshot", "take", "tpch"], env)
    second = _datafoundry(v, "e2e", "snapshot take again", ["snapshot", "take", "tpch"], env)
    v.record(
        "e2e",
        "an unchanged source reuses its snapshot",
        first.endswith("created") and second == first.replace("created", "unchanged"),
        f"{first} / {second}",
    )
    snapshot = first.split()[0] if first else ""
    diff = _datafoundry(v, "e2e", "snapshot diff", ["snapshot", "diff", snapshot, snapshot], env)
    v.record("e2e", "a snapshot diffed with itself has no changes", diff == "No changes.", diff)
    analyzed = _datafoundry(v, "e2e", "analyze", ["analyze", "tpch"], env)
    run_id, _, status = analyzed.partition(" ")
    v.record("e2e", "run completed", status == "completed", analyzed)
    printed = _datafoundry(
        v, "e2e", "report", ["report", run_id, "--out", str(work / "report")], env
    ).splitlines()
    if len(printed) != 2 or not all(Path(p).is_file() for p in printed):
        v.record("e2e", "run.json and run.html written", False, " / ".join(printed))
        return
    report_path, page_path = printed
    check_page(v, "e2e", Path(report_path), Path(page_path))
    report = json.loads(Path(report_path).read_text("utf-8"))
    kinds = [c["kind"] for c in report["claims"]]
    for kind, key in (
        ("key", "e2e_keys"),
        ("relationship", "e2e_relationships"),
        ("finding", "e2e_findings"),
    ):
        v.record(
            "e2e",
            f"{kind} count",
            kinds.count(kind) == EXPECTED[key],
            f"{kinds.count(kind)}, expected {EXPECTED[key]}",
        )
    model = report["run"]["config"]["model"]
    v.record(
        "e2e",
        "run records its model",
        model["kind"] == EXPECTED["e2e_model_kind"],
        model["version"],
    )
    v.record(
        "e2e",
        "every claim carries Evidence",
        all("evidence" in c for c in report["claims"]),
    )
    _e2e_generate(v, work, env, run_id, report["run"]["metadata"]["row_counts"])
    contract_run = v.command(
        "e2e",
        "contract run",
        ["datafoundry", "contract", "run", "--defect", "book_title_server_error"],
        env,
    )
    v.record(
        "e2e", "contract run is stored and prints its ID", len(contract_run.stdout.strip()) == 36
    )
    # Each Violation's line on stderr starts with its ID; replayed on a fresh sample.
    found = [
        line.split()[0] for line in contract_run.stderr.splitlines() if "  POST /books  " in line
    ]
    v.record(
        "e2e", "contract run reports the defect, replayed", bool(found), contract_run.stderr[-300:]
    )
    if found:
        replayed = _datafoundry(v, "e2e", "contract replay", ["contract", "replay", found[0]], env)
        v.record(
            "e2e",
            "contract replay prints its outcome",
            replayed.startswith("reproduced "),
            replayed,
        )
        judged = _datafoundry(
            v, "e2e", "contract verdict", ["contract", "verdict", found[0], "accept"], env
        )
        v.record("e2e", "contract verdict prints its ID", len(judged) == 36, judged)
    contract_pages = _datafoundry(
        v,
        "e2e",
        "contract report",
        ["contract", "report", contract_run.stdout.strip(), "--out", str(work / "contract")],
        env,
    ).splitlines()
    # The JSON, the page, then the run's kept junit report and pytest file.
    page = Path(contract_pages[1]) if len(contract_pages) == 4 else None
    v.record(
        "e2e",
        "contract report writes the page, scriptless, naming each Violation and its Verdict",
        page is not None
        and page.is_file()
        and all(Path(written).is_file() for written in contract_pages)
        and "default-src 'none'" in (text := page.read_text("utf-8"))
        and "<script" not in text
        and all(id_ in text for id_ in found)
        and (not found or "<td>defect</td>" in text),
        " / ".join(contract_pages),
    )
    password = make_url(database_url).password or ""
    lines = [
        (path.name, json.loads(line))
        for path in logs.glob("*.jsonl")
        for line in path.read_text("utf-8").splitlines()
    ]
    v.record(
        "e2e",
        "every log line has a trace ID",
        bool(lines) and all(len(line.get("trace_id", "")) == 32 for _, line in lines),
        f"{len(lines)} lines in {len(list(logs.glob('*.jsonl')))} files",
    )
    leaked = [name for name, line in lines if password and password in json.dumps(line)] + [
        name for name, line in lines if "postgresql" in json.dumps(line)
    ]
    v.record(
        "e2e",
        "no log line holds the password or a connection URL",
        not leaked,
        ", ".join(set(leaked)),
    )
    v.record(
        "e2e",
        "run events carry the run ID",
        any(
            line.get("event") == "run.completed" and line.get("run_id") == run_id
            for _, line in lines
        ),
    )


def _e2e_generate(
    v: Verifier, work: Path, env: dict[str, str], run_id: str, source_rows: dict[str, int]
) -> None:
    """Data Mirage: two copies with one seed are identical, and keep counts, Keys and
    Relationships."""
    copies = [work / "synthetic-a.sqlite", work / "synthetic-b.sqlite"]
    for copy in copies:
        args = ["generate", run_id, "--seed", "1", "--out", str(copy)]
        _datafoundry(v, "e2e", f"generate {copy.name}", args, env)
    if not all(c.is_file() and c.with_suffix(".json").is_file() for c in copies):
        v.record("e2e", "generate wrote its SQLite files and records", False)
        return
    first, second = (json.loads(c.with_suffix(".json").read_text("utf-8")) for c in copies)
    v.record(
        "e2e",
        "generate: the same seed gives the same file",
        first["sha256"] == second["sha256"] == hashlib.sha256(copies[0].read_bytes()).hexdigest(),
    )
    v.record(
        "e2e",
        "generate: no Key or Relationship is broken",
        bool(first["relationships"]) and all(c["violations"] == 0 for c in first["checks"]),
        f"{len(first['keys'])} Keys, {len(first['relationships'])} Relationships",
    )
    recorded = {t["name"]: t["rows"] for t in first["tables"]}
    with closing(sqlite3.connect(f"file:{copies[0].as_posix()}?mode=ro", uri=True)) as synthetic:
        written = {
            name: synthetic.execute(
                f'SELECT count(*) FROM "{name.partition(".")[2]}"'  # noqa: S608 - our names
            ).fetchone()[0]
            for name in recorded
        }
        broken = synthetic.execute("PRAGMA foreign_key_check").fetchall()
    v.record(
        "e2e",
        "generate: row counts match the source",
        written == recorded == source_rows,
        f"{sum(written.values())} rows in {len(written)} tables",
    )
    v.record("e2e", "generate: SQLite finds no foreign key violation", not broken)
    # The product sets no fidelity bar (ticket 103); the evaluation suite does (ticket 106).
    measured = {f: first[f] for f in ("fidelity", "baseline_fidelity")}
    scores = {
        f: [
            m["score"]
            for part in ("columns", "pairs", "relationships", "cross_pairs")
            for m in fidelity[part]
        ]
        for f, fidelity in measured.items()
    }
    pairs = {
        f: statistics.median(m["score"] for m in fidelity["pairs"]) if fidelity["pairs"] else None
        for f, fidelity in measured.items()
    }
    v.record(
        "e2e",
        "generate: fidelity is measured for the copula and the baseline",
        all(s and all(0 <= x <= 1 for x in s) for s in scores.values()),
        f"median pair fidelity: copula {pairs['fidelity']}, baseline {pairs['baseline_fidelity']}",
    )
    # Risk is reported, never blocking (ticket 104), so this checks that it is measured.
    risk = first["privacy_risk"]
    shares = [t["dcr_share"] for t in risk["tables"] if t["dcr_share"] is not None]
    v.record(
        "e2e",
        "generate: privacy risk is measured against the holdout",
        bool(shares) and all(0 <= s <= 1 for s in shares),
        f"{len(risk['tables'])} tables, median distance-to-closest-record share"
        f" {statistics.median(shares) if shares else None}, {len(risk['warnings'])} warnings",
    )
    _datafoundry(
        v,
        "e2e",
        "generate refuses to overwrite a dataset",
        ["generate", run_id, "--out", str(copies[0])],
        env,
        1,
    )
    # The record is stored in synthetic_dataset (ticket 108); the report is built from it.
    reports = work / "dataset-report"
    _datafoundry(
        v, "e2e", "dataset report", ["dataset", "report", first["id"], "--out", str(reports)], env
    )
    stored = reports / "dataset.json"
    v.record(
        "e2e",
        "dataset report: the stored record matches the one beside the file",
        stored.is_file() and json.loads(stored.read_text("utf-8")) == first,
    )
    if (reports / "dataset.html").is_file():
        check_offline(v, "e2e", stored, reports / "dataset.html", "dataset-data")
    else:
        v.record("e2e", "dataset report wrote dataset.html", False)


class _Page(HTMLParser):
    """The tags of a page, and the text of each <script> with an id."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.scripts: dict[str, str] = {}
        self._script: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        self._script = (dict(attrs).get("id") or "") if tag == "script" else None

    def handle_data(self, data: str) -> None:
        if self._script:
            self.scripts[self._script] = self.scripts.get(self._script, "") + data

    def handle_endtag(self, tag: str) -> None:
        self._script = None


def check_page(v: Verifier, stage: str, json_path: Path, page_path: Path) -> None:
    """run.html works offline and embeds exactly the document in run.json."""
    text = check_offline(v, stage, json_path, page_path, "run-data")
    page = _Page()
    page.feed(text)
    v.record(
        stage,
        "run.html inlines Cytoscape.js and the page script",
        "cytoscape" in text and sum(t == "script" for t, _ in page.tags) == 3,
    )


def check_offline(v: Verifier, stage: str, json_path: Path, page_path: Path, data_id: str) -> str:
    """A page works offline and embeds exactly the JSON document beside it. Returns its text."""
    name = page_path.name
    text = page_path.read_text("utf-8")
    page = _Page()
    page.feed(text)
    policies = [
        a.get("content") or ""
        for t, a in page.tags
        if t == "meta" and a.get("http-equiv") == "Content-Security-Policy"
    ]
    v.record(
        stage,
        f"{name} forbids network fetches (CSP default-src 'none')",
        len(policies) == 1 and "default-src 'none'" in policies[0],
    )
    # ADR 0012: the top bar links to the JSON written beside the page; a link loads nothing.
    external = [
        f"{name}={value}"
        for tag, attrs in page.tags
        for name, value in attrs.items()
        if name in ("src", "href", "action")
        and value
        and not value.startswith("#")
        and not (tag == "a" and name == "href" and value == json_path.name)
    ]
    v.record(
        stage,
        f"{name} loads nothing from outside the file (links only to its anchors and"
        f" {json_path.name})",
        not external and "url(http" not in text and "@import" not in text,
        ", ".join(external)[:160],
    )
    embedded = page.scripts.get(data_id)
    same = embedded is not None and json.loads(embedded) == json.loads(json_path.read_text("utf-8"))
    v.record(stage, f"{name} embeds the same document as {json_path.name}", same)
    return text


REPORT_SCRIPT = """
import sys
from pathlib import Path
from schema_archaeologist import api
from schema_archaeologist.evaluation import benchmarks as b
db = b.prepare(b.load_benchmark("chinook"))
a = api.in_memory()
s = api.add_source(a, name="chinook", url=f"sqlite:///{Path(db).as_posix()}")
api.take_snapshot(a, s, None)
r = api.build_report(a, api.analyze(a, s, None, trace_id="0" * 32).id)
print(api.write_json_report(r, Path(sys.argv[1])))
print(api.write_html_report(r, Path(sys.argv[1])))
"""


def report_html(v: Verifier, work: Path) -> None:
    """Analyze stripped Chinook with in-memory app state and check the page it reports."""
    out = work / "report-html"
    printed = v.command(
        "report-html",
        "write run.json and run.html for stripped Chinook",
        ["python", "-c", REPORT_SCRIPT, str(out)],
    ).stdout.splitlines()
    if len(printed) != 2:
        v.record("report-html", "both files written", False, " / ".join(printed))
        return
    json_path, page_path = (Path(p) for p in printed)
    check_page(v, "report-html", json_path, page_path)
    report = json.loads(json_path.read_text("utf-8"))
    claim_ids = [c["id"] for c in report["claims"]]
    text = page_path.read_text("utf-8")
    v.record(
        "report-html",
        "every claim ID is in the page for its verdict command",
        bool(claim_ids) and all(i in text for i in claim_ids),
        f"{len(claim_ids)} claims",
    )


NOTE = "verify: shared name only"


def verdict(v: Verifier, work: Path) -> None:
    if not v.postgres_url:
        v.record("verdict", "record and report Verdicts on a scratch database", None, "no URL")
        return
    with scratch_database(v, "verdict") as database_url:
        _verdict_steps(v, work, database_url)


def _report(v: Verifier, env: dict[str, str], run_id: str, out: Path) -> dict[str, Any]:
    printed = _datafoundry(
        v, "verdict", "report", ["report", run_id, "--out", str(out)], env
    ).splitlines()
    if len(printed) != 2:
        return {"claims": [], "verdicts": {}}
    check_page(v, "verdict", Path(printed[0]), Path(printed[1]))
    report: dict[str, Any] = json.loads(Path(printed[0]).read_text("utf-8"))
    report["page"] = Path(printed[1]).read_text("utf-8")
    return report


def _verdict_steps(v: Verifier, work: Path, database_url: str) -> None:
    logs = work / "verdict-logs"
    env = {"DATAFOUNDRY_DATABASE_URL": database_url, "DATAFOUNDRY_LOG_DIR": str(logs)}
    stripped = v.command(
        "verdict",
        "prepare stripped Chinook",
        [
            "python",
            "-c",
            "from schema_archaeologist.evaluation import benchmarks as b;"
            "print(b.prepare(b.load_benchmark('chinook')))",
        ],
    ).stdout.strip()
    source_url = f"sqlite:///{Path(stripped).as_posix()}"
    _datafoundry(v, "verdict", "source add", ["source", "add", "chinook", source_url], env)
    _datafoundry(v, "verdict", "snapshot take", ["snapshot", "take", "chinook"], env)
    first = _datafoundry(v, "verdict", "analyze", ["analyze", "chinook"], env).split(" ")[0]
    before = _report(v, env, first, work / "verdict-first")
    link = next((c for c in before["claims"] if c["kind"] == "relationship"), None)
    key = next((c for c in before["claims"] if c["kind"] == "key"), None)
    if not link or not key:
        v.record("verdict", "the run has a Relationship and a Key to judge", False)
        return
    rejected = _datafoundry(
        v,
        "verdict",
        "verdict reject with a note",
        ["verdict", "reject", link["id"], "--note", NOTE, "--by", "verifier"],
        env,
    )
    accepted = _datafoundry(
        v, "verdict", "verdict accept", ["verdict", "accept", key["id"], "--by", "verifier"], env
    )
    _datafoundry(
        v,
        "verdict",
        "verdict on an unknown claim is refused",
        ["verdict", "accept", "00000000-0000-4000-8000-000000000000"],
        env,
        1,
    )
    second = _datafoundry(v, "verdict", "analyze again", ["analyze", "chinook"], env).split(" ")[0]
    after = _report(v, env, second, work / "verdict-second")
    later = {_subject(c): c for c in after["claims"]}
    again: dict[str, Any] = later.get(_subject(key), {})
    shown: dict[str, Any] = after["verdicts"].get(again.get("id"), {})
    v.record(
        "verdict",
        "the next run's report shows the accept, made in the first run, and keeps the score",
        shown.get("id") == accepted
        and shown.get("run_id") == first
        and again.get("confidence") == key["confidence"],
        f"{shown.get('decision')} in {str(shown.get('run_id'))[:8]}",
    )
    applied = after.get("run", {}).get("config", {}).get("verdict_ids")
    v.record(
        "verdict",
        "a rejected claim is not selected again",
        _subject(link) not in later and applied == [rejected],
        f"verdict_ids {applied}",
    )
    judged = _report(v, env, first, work / "verdict-first-again")
    v.record("verdict", "run.html shows the note", NOTE in judged.get("page", ""))
    database = make_url(database_url).database or ""
    try:
        with psycopg.connect(_psycopg_url(database_url, database)) as connection:
            connection.execute("UPDATE verdict SET decision = 'accept'")
        v.record("verdict", "the verdict table is append-only", False, "UPDATE succeeded")
    except psycopg.Error as error:
        v.record("verdict", "the verdict table is append-only", "append-only" in str(error))
    lines = [
        json.loads(line)
        for path in logs.glob("*-verdict-*.jsonl")
        for line in path.read_text("utf-8").splitlines()
    ]
    recorded = {line.get("verdict_id") for line in lines if line.get("event") == "verdict.recorded"}
    v.record(
        "verdict",
        "verdict.recorded events carry the Verdict IDs, never the note",
        recorded == {rejected, accepted} and NOTE not in json.dumps(lines),
        f"{len(recorded)} events",
    )


SUBJECT_FIELDS = (
    "kind",
    "asset",
    "columns",
    "dependent_asset",
    "dependent_columns",
    "referenced_asset",
    "referenced_columns",
    "finding",
)


def _subject(claim: dict[str, Any]) -> tuple[str, ...]:
    """What a claim is about, independent of its ID and run."""
    return tuple(json.dumps(claim.get(k)) for k in SUBJECT_FIELDS)


def write_results(v: Verifier, started: datetime) -> Path:
    directory = ROOT / "verification-results"
    directory.mkdir(exist_ok=True)
    path = directory / f"{started:%Y%m%dT%H%M%SZ}.md"
    counts = {s: sum(r.status == s for r in v.results) for s in ("PASS", "FAIL", "SKIP")}
    rows = "\n".join(
        f"| {r.status} | {r.stage} | {r.name} | {r.detail.replace('|', '/')} |" for r in v.results
    )
    path.write_text(
        f"# Verification {started:%Y-%m-%d %H:%M} UTC\n\n"
        f"{counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped.\n\n"
        "| Status | Stage | Check | Detail |\n|---|---|---|---|\n"
        f"{rows}\n",
        encoding="utf-8",
        newline="",
    )
    record = {
        "id": path.stem,
        "started": started.isoformat(),
        "duration_s": round((datetime.now(UTC) - started).total_seconds(), 1),
        "commit": _git("rev-parse", "HEAD") or "unknown",
        "dirty": bool(_git("status", "--porcelain", "--untracked-files=no")),
        "postgres": bool(v.postgres_url),
        "stages": [
            {
                "name": stage,
                "duration_s": round(seconds, 1),
                "checks": sum(r.stage == stage for r in v.results),
                "status": _stage_status([r.status for r in v.results if r.stage == stage]),
            }
            for stage, seconds in v.timings.items()
        ],
        "results": [asdict(r) for r in v.results],
    }
    path.with_suffix(".json").write_text(json.dumps(record, indent=2), "utf-8", newline="")
    records = [json.loads(p.read_text("utf-8")) for p in sorted(directory.glob("*.json"))]
    page = verify_report.render(record, verify_report.past_runs(directory, records))
    path.with_suffix(".html").write_text(page, encoding="utf-8", newline="")
    return path


def _stage_status(statuses: list[str]) -> str:
    return "FAIL" if "FAIL" in statuses else "PASS" if "PASS" in statuses else "SKIP"


def _git(*args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        ["git", *args],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--stage", action="append", choices=STAGES, help="Run only this stage.")
    parser.add_argument(
        "--postgres-url",
        default=os.environ.get("DATAFOUNDRY_TEST_DATABASE_URL"),
        help="A PostgreSQL maintenance database URL. Default: DATAFOUNDRY_TEST_DATABASE_URL.",
    )
    options = parser.parse_args()
    stages = options.stage or list(STAGES)
    started = datetime.now(UTC)
    v = Verifier(postgres_url=options.postgres_url)
    with tempfile.TemporaryDirectory(prefix="datafoundry-verify-") as temporary:
        work = Path(temporary)
        # No command here may open the person's own local app state (ADR 0026).
        os.environ["DATAFOUNDRY_STATE_DIR"] = str(work / "state")
        for stage in stages:
            print(f"== {stage}", flush=True)
            began = time.perf_counter()
            {
                "static": lambda: static(v),
                "tests": lambda: tests(v),
                "benchmark": lambda: benchmark(v),
                "eval": lambda: evaluation(v, work),
                "e2e": lambda: e2e(v, work),
                "report-html": lambda: report_html(v, work),
                "verdict": lambda: verdict(v, work),
                "engine-parity": lambda: engine_parity(v),
                "dirty": lambda: dirty(v, work),
            }[stage]()
            v.timings[stage] = time.perf_counter() - began
    path = write_results(v, started)
    failed = sum(r.status == "FAIL" for r in v.results)
    print(f"\n{len(v.results)} checks, {failed} failed. Results: {path} and its .html")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
