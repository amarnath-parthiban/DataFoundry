"""The `datafoundry` commands through `run`, with in-memory app state and real log files."""

import json
import logging
import re
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config

from contract_breaker import api as contract
from data_mirage import api as mirage
from datafoundry_cli import logs, main
from intent_compiler import api as intent
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api

COMMIT = "f" * 40


@pytest.fixture(autouse=True)
def app_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> api.Adapters:
    adapters = api.in_memory()
    monkeypatch.setattr(main, "adapters", lambda: adapters)
    datasets = mirage.in_memory()
    monkeypatch.setattr(main, "datasets", lambda: datasets)
    store = autopsy.in_memory()
    monkeypatch.setattr(main, "autopsy_store", lambda: store)
    runs = contract.in_memory()
    monkeypatch.setattr(main, "contract_store", lambda: runs)
    intents = intent.in_memory()
    monkeypatch.setattr(main, "intent_store", lambda: intents)
    monkeypatch.setattr(intent, "RUNS_ROOT", tmp_path / "intent-runs")
    monkeypatch.setattr(main, "code_commit", lambda: COMMIT)
    monkeypatch.setenv("DATAFOUNDRY_LOG_DIR", str(tmp_path / "logs"))
    return adapters


@pytest.fixture
def music_db(tmp_path: Path) -> Path:
    path = tmp_path / "music.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE artist (artist_id INTEGER PRIMARY KEY, name TEXT)")
    connection.close()
    return path


def _log_lines(tmp_path: Path, command: str) -> list[dict[str, Any]]:
    (path,) = (tmp_path / "logs").glob(f"*-{command}-*.jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_production_source_is_refused_until_the_mark_is_cleared(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refused(*args: str) -> None:
        assert main.run([*args]) == 1
        assert "'music' is marked production" in capsys.readouterr().err

    def production() -> bool:
        assert main.run(["source", "list", "--json"]) == 0
        (row,) = json.loads(capsys.readouterr().out)
        return bool(row["production"])

    url = f"sqlite:///{music_db.as_posix()}"
    assert main.run(["source", "add", "music", url, "--production"]) == 0
    capsys.readouterr()
    assert production()
    refused("snapshot", "take", "music")
    assert main.run(["source", "mark", "music"]) == 2  # says which mark, or nothing changes
    capsys.readouterr()
    assert main.run(["source", "mark", "music", "--not-production"]) == 0
    assert capsys.readouterr().out == "music not production\n"
    assert not production()

    assert main.run(["snapshot", "take", "music"]) == 0
    assert main.run(["analyze", "music"]) == 0
    run_id = capsys.readouterr().out.split()[-2]
    written = tmp_path / "artists.yaml"
    written.write_text(
        "source: music\nsteps:\n  - {name: a, op: read, table: main.artist}\n", encoding="utf-8"
    )
    compiled = ["intent", "compile", "--source", "music", "--file", str(written)]
    assert main.run(compiled) == 0
    plan_id = capsys.readouterr().out.split()[1].rstrip(",")

    assert main.run(["source", "mark", "music", "--production"]) == 0
    assert capsys.readouterr().out == "music production\n"
    refused("snapshot", "take", "music")
    refused("analyze", "music")
    refused("generate", run_id, "--out", str(tmp_path / "copy.sqlite"))
    refused("intent", "run", plan_id)
    assert main.run(compiled) == 1
    assert "[production_source]" in "".join(capsys.readouterr())
    assert not (tmp_path / "copy.sqlite").exists()
    # What is already stored stays readable.
    assert main.run(["report", run_id, "--out", str(tmp_path / "report")]) == 0
    assert main.run(["intent", "plan", plan_id]) == 0


def test_a_production_source_is_refused_before_its_password_is_asked_for(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LIVE_PASSWORD", raising=False)
    url = "postgresql://reader@127.0.0.1/live"
    add = ["source", "add", "live", url, "--password-env", "LIVE_PASSWORD", "--production"]
    assert main.run(add) == 0
    for argv in (["snapshot", "take", "live"], ["analyze", "live"]):
        assert main.run(argv) == 1
        err = capsys.readouterr().err
        assert "marked production" in err
        assert "LIVE_PASSWORD" not in err


def test_source_snapshot_and_diff(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"]) == 0
    assert main.run(["snapshot", "take", "music"]) == 0
    first_id, status = capsys.readouterr().out.split()[-2:]
    assert status == "created"

    with sqlite3.connect(music_db) as connection:
        connection.execute("ALTER TABLE artist ADD COLUMN country TEXT")
    connection.close()
    assert main.run(["snapshot", "take", "music"]) == 0
    second_id = capsys.readouterr().out.split()[0]
    assert main.run(["snapshot", "diff", first_id, second_id]) == 0
    assert capsys.readouterr().out.strip() == "+ column main.artist.country TEXT NULL"

    assert main.run(["snapshot", "diff", first_id, first_id]) == 0
    assert capsys.readouterr().out.strip() == "No changes."


def test_every_line_carries_the_trace_id_and_events_are_bracketed(
    music_db: Path, tmp_path: Path
) -> None:
    main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"])
    main.run(["snapshot", "take", "music"])

    lines = _log_lines(tmp_path, "snapshot-take")
    assert [line["event"] for line in lines] == [
        "command.started",
        "snapshot.created",
        "command.completed",
    ]
    trace_id = lines[0]["trace_id"]
    assert len(trace_id) == 32
    assert all(line["trace_id"] == trace_id for line in lines)
    assert lines[0]["schema_version"] == 1
    assert lines[1]["asset_count"] == 1
    assert lines[-1]["exit_code"] == 0


def test_password_url_is_refused_and_never_logged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "hunter2-very-secret"  # noqa: S105
    code = main.run(["source", "add", "pg", f"postgresql://reader:{secret}@127.0.0.1/pagila"])

    assert code == 1
    captured = capsys.readouterr()
    assert "contains a password" in captured.err
    log_text = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "logs").iterdir())
    assert secret not in log_text + captured.out + captured.err
    assert _log_lines(tmp_path, "source-add")[-1]["event"] == "command.failed"


def test_a_remote_mysql_source_needs_the_flag(
    app_state: api.Adapters, capsys: pytest.CaptureFixture[str]
) -> None:
    remote = ["source", "add", "shop", "mysql://reader@db.example/shop"]

    assert main.run(remote) == 1
    assert "--allow-remote" in capsys.readouterr().err
    assert api.list_sources(app_state) == []

    assert main.run([*remote, "--allow-remote"]) == 0
    assert [source.name for source in api.list_sources(app_state)] == ["shop"]


def test_missing_password_variable_is_reported(
    app_state: api.Adapters, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("PAGILA_PASSWORD", raising=False)
    api.add_source(
        app_state,
        name="pg",
        url="postgresql://reader@127.0.0.1/x",
        password_env="PAGILA_PASSWORD",  # noqa: S106
    )

    assert main.run(["snapshot", "take", "pg"]) == 1
    assert "PAGILA_PASSWORD" in capsys.readouterr().err


def test_usage_errors_exit_2_and_help_writes_no_log(tmp_path: Path) -> None:
    assert main.run(["snapshot", "diff", "not-a-uuid", "x"]) == 2
    assert main.run(["--help"]) == 0
    assert [p.name.split("-", 1)[1].rsplit("-", 1)[0] for p in (tmp_path / "logs").iterdir()] == [
        "snapshot-diff"
    ]


def test_event_fields_must_not_collide_with_reserved_keys() -> None:
    record = logging.LogRecord("x", logging.INFO, "", 0, "m", None, None)
    record.severity = "boom"
    with pytest.raises(ValueError, match="reserved"):
        logs.JsonFormatter().format(record)


def test_unknown_command_logs_no_argv_text(tmp_path: Path) -> None:
    secret = "hunter2-very-secret"  # noqa: S105
    assert main.run([f"postgresql://reader:{secret}@127.0.0.1/pagila"]) == 2

    (path,) = (tmp_path / "logs").iterdir()
    assert "-unknown-" in path.name
    assert secret not in path.name + path.read_text(encoding="utf-8")


def test_every_registered_command_has_a_logged_name() -> None:
    import typer

    root = typer.main.get_command(main.app)
    registered = {
        (name, *([sub] if sub else []))
        for name, command in root.commands.items()  # type: ignore[attr-defined]
        for sub in getattr(command, "commands", None) or [None]
    }
    assert registered == set(main.COMMANDS)


def test_analyze_events_and_run_metadata_share_the_trace_id(
    app_state: api.Adapters, music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"])
    main.run(["snapshot", "take", "music"])
    capsys.readouterr()
    assert main.run(["analyze", "music"]) == 0
    captured = capsys.readouterr()
    run_id, status = captured.out.split()
    assert "Findings" in captured.err
    assert "Checks: 0 done, 0 left out by a search cap, 0 failed." in captured.err
    assert "Undecided claims: 0, which the run nearly selected." in captured.err

    lines = [line for line in _log_lines(tmp_path, "analyze") if line["event"] != "probe.batch"]
    assert [(line["event"], line.get("phase")) for line in lines] == [
        ("command.started", None),
        ("run.started", None),
        ("phase.completed", "read structure"),
        ("phase.completed", "profile"),
        ("phase.completed", "generate candidates"),
        ("phase.completed", "prune"),
        ("phase.completed", "probe containment"),
        ("phase.completed", "score"),
        ("phase.completed", "select"),
        ("phase.completed", "reconcile"),
        ("phase.completed", "derive Findings"),
        ("phase.completed", "label roles"),
        ("phase.completed", "persist"),
        ("run.completed", None),
        ("command.completed", None),
    ]
    trace_id = lines[0]["trace_id"]
    assert all(line["trace_id"] == trace_id for line in lines)
    assert {line.get("run_id") for line in lines[1:-1]} == {run_id}
    assert "run_id" not in lines[0]
    assert "run_id" not in lines[-1]

    assert "minimum and maximum of each column are stored" in captured.err
    assert main.run(["analyze", "music", "--no-values"]) == 0
    captured = capsys.readouterr()
    assert "Real values: none are stored" in captured.err
    without = api.build_report(app_state, uuid.UUID(captured.out.split()[0]))
    assert {(p.min_value, p.max_value) for p in without.profiles} == {(None, None)}

    run = api.get_run(app_state, uuid.UUID(run_id))
    assert status == run.status == "completed"
    assert run.metadata.trace_id == trace_id
    assert run.metadata.row_counts == {"main.artist": 0}


@pytest.fixture
def shop_db(tmp_path: Path) -> Path:
    """A database with one Relationship to narrate: orders (customer_id) -> customer."""
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            CREATE TABLE customer (customer_id INTEGER PRIMARY KEY, email TEXT);
            CREATE TABLE orders (order_id INTEGER PRIMARY KEY, customer_id INTEGER);
        """)
        connection.executemany(
            "INSERT INTO customer VALUES (?, ?)", [(i, f"c{i}") for i in range(20)]
        )
        connection.executemany("INSERT INTO orders VALUES (?, ?)", [(i, i % 20) for i in range(60)])
    connection.close()
    return path


class _Explains:
    """Schema Archaeologist's NarrationModel: two plain sentences that quote nothing."""

    temperature = 0.0

    def answer(self, prompt: Any) -> api.ModelReply:
        text = json.dumps({"reason": "The names match.", "contrast": "It beat its rivals."})
        return api.ModelReply(text, "fake", "sha256:fake", 1)


def test_analyze_narrates_only_when_asked_and_goes_on_without_ollama(
    app_state: api.Adapters,
    shop_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main.run(["source", "add", "shop", f"sqlite:///{shop_db.as_posix()}"])
    main.run(["snapshot", "take", "shop"])
    monkeypatch.setattr(main, "narrator", lambda model: _Explains())
    capsys.readouterr()

    assert main.run(["analyze", "shop"]) == 0
    assert "Narrated" not in capsys.readouterr().err
    assert main.run(["analyze", "shop", "--narrate"]) == 0
    printed = capsys.readouterr()
    assert "Narrated 1 of 1 Relationships" in printed.err
    narration = api.get_run(app_state, uuid.UUID(printed.out.split()[0])).metadata.narration
    assert narration is not None
    assert [n.text for n in narration.claims] == ["The names match. It beat its rivals."]

    monkeypatch.setattr(main, "narrator", lambda model: _Down())
    assert main.run(["analyze", "shop", "--narrate"]) == 0
    printed = capsys.readouterr()
    assert "Narration skipped: Ollama is not reachable" in printed.err
    assert api.get_run(app_state, uuid.UUID(printed.out.split()[0])).metadata.narration is None


def test_narrate_eval_writes_its_report_once(
    shop_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(main, "narrator", lambda model: _Explains())
    monkeypatch.setattr(api, "evaluate_narration", _on(shop_db, api.evaluate_narration))
    out = tmp_path / "narration"

    assert main.run(["narrate-eval", "--benchmark", "chinook", "--out", str(out)]) == 0
    printed = capsys.readouterr()
    assert printed.out.strip() == str(out / "narration_evaluation.json")
    assert "pass  validity 1.00" in printed.err
    assert main.run(["narrate-eval", "--benchmark", "chinook", "--out", str(out)]) == 1
    assert "never overwritten" in capsys.readouterr().err
    assert main.run(["narrate-eval", "--benchmark", "nope"]) == 1
    assert "Unknown benchmark nope" in capsys.readouterr().err


def _on(database: Path, evaluate: Any) -> Any:
    """`evaluate_narration` with every benchmark replaced by `database`."""
    from schema_archaeologist.evaluation import narration

    def run(*args: Any, **kwargs: Any) -> Any:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(narration, "load_benchmark", lambda name: None)
            patch.setattr(narration, "prepare", lambda benchmark, cache: database)
            return evaluate(*args, **kwargs)

    return run


def test_analyze_needs_a_snapshot(music_db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"])
    assert main.run(["analyze", "music"]) == 1
    assert "No snapshot" in capsys.readouterr().err


def test_report_writes_the_run_as_json_and_html(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"])
    main.run(["snapshot", "take", "music"])
    capsys.readouterr()
    main.run(["analyze", "music"])
    run_id = capsys.readouterr().out.split()[0]

    assert main.run(["report", run_id, "--out", str(tmp_path / "report")]) == 0
    path, page = (Path(line) for line in capsys.readouterr().out.splitlines())
    assert (path.name, page.name) == ("run.json", "run.html")
    assert run_id in page.read_text(encoding="utf-8")
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["source_name"] == "music"
    assert report["run"]["id"] == run_id
    assert {c["kind"] for c in report["claims"]} <= {"key", "relationship", "finding", "role"}
    assert main.run(["report", "not-a-run"]) == 2


def test_document_writes_one_page_to_send_and_says_which(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"])
    main.run(["snapshot", "take", "music"])
    capsys.readouterr()
    main.run(["analyze", "music"])
    run_id = capsys.readouterr().out.split()[0]

    out = tmp_path / "to-send"
    assert main.run(["document", run_id, "--out", str(out)]) == 0
    printed = capsys.readouterr()
    assert [*out.iterdir()] == [Path(printed.out.strip())] == [out / "document.html"]
    assert "Send this file only" in printed.err
    assert "artist_id" in (out / "document.html").read_text(encoding="utf-8")
    assert main.run(["document", "not-a-run"]) == 2
    assert main.run(["document", str(uuid.uuid4())]) == 1


def test_report_lists_the_undecided_claims_and_a_verdict_on_one(
    app_state: api.Adapters,
    shop_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main.run(["source", "add", "shop", f"sqlite:///{shop_db.as_posix()}"])
    main.run(["snapshot", "take", "shop"])
    strict = api.RunConfig(
        model=app_state.model,
        model_sha256=app_state.model_sha256,
        min_key_confidence=0.99,
        min_relationship_confidence=0.99,
    )
    source = api.get_source(app_state, "shop")
    run = api.analyze(app_state, source, None, trace_id="a" * 32, config=strict)
    capsys.readouterr()

    main.run(["report", str(run.id), "--out", str(tmp_path / "first")])
    printed = capsys.readouterr()
    written = json.loads(Path(printed.out.splitlines()[0]).read_text(encoding="utf-8"))
    (link,) = [c for c in written["undecided"] if c["kind"] == "relationship"]
    assert link["id"] not in {c["id"] for c in written["claims"]}
    assert (
        f"Undecided relationship {link['id']}: {link['dependent_asset']} (customer_id) -> "
        f"{link['referenced_asset']} (customer_id). It scored "
    ) in printed.err

    assert main.run(["verdict", "accept", link["id"]]) == 0
    capsys.readouterr()
    main.run(["report", str(run.id), "--out", str(tmp_path / "second")])
    assert f"Undecided relationship {link['id']} [accepted]: " in capsys.readouterr().err


def test_export_prints_ddl_or_a_diagram_and_validates_only_on_an_empty_database(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"])
    main.run(["snapshot", "take", "music"])
    capsys.readouterr()
    main.run(["analyze", "music"])
    run_id = capsys.readouterr().out.split()[0]

    shadow = f"sqlite:///{(tmp_path / 'shadow.db').as_posix()}"
    assert main.run(["export", run_id, "--validate", shadow]) == 0
    printed = capsys.readouterr()
    assert printed.out.startswith("-- Constraints exported by DataFoundry")
    assert "The DDL applies" in printed.err
    assert main.run(["export", run_id, "--format", "mermaid"]) == 0
    assert capsys.readouterr().out.startswith("erDiagram\n")
    assert main.run(["export", run_id, "--validate", f"sqlite:///{music_db.as_posix()}"]) == 1
    assert "not empty" in capsys.readouterr().err


def test_run_diff_writes_json_and_html(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"])
    main.run(["snapshot", "take", "music"])
    capsys.readouterr()
    run_ids = []
    for _ in range(2):
        main.run(["analyze", "music"])
        run_ids.append(capsys.readouterr().out.split()[0])

    assert main.run(["run", "diff", *run_ids, "--out", str(tmp_path / "diff")]) == 0
    printed = capsys.readouterr()
    assert [Path(line).name for line in printed.out.splitlines()] == ["diff.json", "diff.html"]
    assert "0 added, 0 removed, 0 changed" in printed.err
    assert main.run(["run", "diff", "not-a-run", run_ids[0]]) == 2


def test_eval_refuses_unknown_benchmarks_a_single_fold_and_an_existing_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main.run(["eval", "--benchmark", "nope"]) == 1
    assert (
        "Unknown benchmark nope. Choose from adventureworks, chinook, employees, northwind,"
        " pagila, tpch." in capsys.readouterr().err
    )
    assert main.run(["eval", "--benchmark", "tpch"]) == 1
    assert "at least two benchmarks" in capsys.readouterr().err
    assert main.run(["eval", "--out", str(tmp_path)]) == 1
    assert "already exists" in capsys.readouterr().err


def test_dataset_eval_refuses_unknown_benchmarks_and_an_existing_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main.run(["dataset", "eval", "--benchmark", "nope"]) == 2  # a usage error
    assert "Unknown benchmark nope." in capsys.readouterr().err
    assert main.run(["dataset", "eval", "--out", str(tmp_path)]) == 1
    assert "already exists" in capsys.readouterr().err


def test_dataset_eval_says_when_the_rare_copy_bar_judged_no_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def database(name: str, assessed: float | None) -> dict[str, Any]:
        seed = {"seed": 0, "seconds": 1.0, "max_assessed_rare_copy_excess": assessed}
        return {
            "database": name,
            "engine": "sqlite",
            "source_sha256": "0" * 64,
            "tables": 1,
            "keys": 0,
            "relationships": 0,
            "seeds": [seed],
            "summary": {},
            "passed": True,
        }

    report = mirage.MirageEvaluation.model_validate(
        {
            "data_mirage_version": "0",
            "config": {},
            "pass_bar": {},
            "trace_id": "e" * 32,
            "started_at": datetime.now(UTC),
            "databases": [database("chinook", None), database("tpch", -0.1)],
        }
    )
    monkeypatch.setattr(mirage, "evaluate_benchmarks", lambda *_, **__: report)
    out = tmp_path / "evaluation"
    args = ["dataset", "eval", "--benchmark", "chinook", "--benchmark", "tpch", "--out", str(out)]
    assert main.run(args) == 0
    err = capsys.readouterr().err
    (chinook,) = [line for line in err.splitlines() if "chinook" in line]
    (tpch,) = [line for line in err.splitlines() if "tpch" in line]
    assert "rare-copy not judged (too few held-out rows)" in chinook
    assert "not judged" not in tpch


def test_generate_names_the_tables_too_small_to_judge_copying(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "visits.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE visit (visit_id INTEGER PRIMARY KEY, day INTEGER)")
        connection.executemany("INSERT INTO visit VALUES (?, ?)", [(i, i % 20) for i in range(50)])
    connection.close()
    main.run(["source", "add", "visits", f"sqlite:///{path.as_posix()}"])
    main.run(["snapshot", "take", "visits"])
    main.run(["analyze", "visits"])
    run_id = capsys.readouterr().out.split()[-2]
    assert main.run(["generate", run_id, "--out", str(tmp_path / "copy.sqlite")]) == 0
    # 10 held-out rows, under the minimum of 125, so the copy check is skipped and says so.
    unjudged = "Copying not judged (too few held-out or generated rows): main.visit."
    assert unjudged in capsys.readouterr().err
    # The experimental DP generator (ADR 0013) needs an epsilon and says what it leaves out.
    dp = ["generate", run_id, "--generator", "dp"]
    assert main.run([*dp, "--out", str(tmp_path / "a.sqlite")]) == 1
    assert "needs an epsilon" in capsys.readouterr().err
    # No noise (inf), NaN, and an epsilon so small the noise scale overflows are all refused.
    for bad in ("inf", "nan", "1e-320"):
        assert main.run([*dp, "--epsilon", bad, "--out", str(tmp_path / f"{bad}.sqlite")]) == 1
        assert "epsilon" in capsys.readouterr().err
        assert not (tmp_path / f"{bad}.sqlite").exists()
    assert main.run([*dp, "--epsilon", "1", "--out", str(tmp_path / "b.sqlite")]) == 0
    assert "The dp generator is an experiment" in capsys.readouterr().err


def test_verdicts_are_recorded_logged_and_reported(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with sqlite3.connect(music_db) as connection:
        connection.executemany("INSERT INTO artist VALUES (?, ?)", [(i, f"a{i}") for i in range(9)])
    connection.close()
    main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"])
    main.run(["snapshot", "take", "music"])
    main.run(["analyze", "music"])
    run_id = capsys.readouterr().out.split()[-2]
    main.run(["report", run_id, "--out", str(tmp_path / "first")])
    report_path = Path(capsys.readouterr().out.splitlines()[0])
    claim_id = json.loads(report_path.read_text(encoding="utf-8"))["claims"][0]["id"]

    assert main.run(["verdict", "reject", claim_id, "--note", "not a key", "--by", "ana"]) == 0
    verdict_id = capsys.readouterr().out.strip()
    assert str(uuid.UUID(verdict_id)) == verdict_id
    (line,) = [
        x for x in _log_lines(tmp_path, "verdict-reject") if x["event"] == "verdict.recorded"
    ]
    assert (line["verdict_id"], line["claim_id"], line["decision"]) == (
        verdict_id,
        claim_id,
        "reject",
    )
    assert "not a key" not in json.dumps(_log_lines(tmp_path, "verdict-reject"))
    # A failed Verdict's logged error and traceback leave its note out too.
    assert main.run(["verdict", "accept", claim_id, "--note", "secret " * 300]) == 1
    failed = _log_lines(tmp_path, "verdict-accept")
    assert failed[-1]["event"] == "command.failed"
    assert "secret" not in json.dumps(failed)

    main.run(["report", run_id, "--out", str(tmp_path / "second")])
    path = Path(capsys.readouterr().out.splitlines()[0])
    verdict = json.loads(path.read_text(encoding="utf-8"))["verdicts"][claim_id]
    assert (verdict["decision"], verdict["note"], verdict["decided_by"]) == (
        "reject",
        "not a key",
        "ana",
    )
    assert main.run(["verdict", "accept", str(uuid.uuid4())]) == 1
    assert "No claim" in capsys.readouterr().err
    assert main.run(["verdict", "accept", "not-a-claim"]) == 2


def _shop(path: Path) -> Path:
    """9 owners and 30 pets."""
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE owner (owner_id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute(
            "CREATE TABLE pet (pet_id INTEGER PRIMARY KEY,"
            " owner_id INTEGER REFERENCES owner (owner_id))"
        )
        connection.executemany("INSERT INTO owner VALUES (?, ?)", [(i, f"o{i}") for i in range(9)])
        connection.executemany("INSERT INTO pet VALUES (?, ?)", [(i, i % 9) for i in range(30)])
    connection.close()
    return path


def test_generate_writes_a_dataset_and_logs_its_events(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _shop(tmp_path / "shop.db")
    main.run(["source", "add", "shop", f"sqlite:///{path.as_posix()}"])
    main.run(["snapshot", "take", "shop"])
    main.run(["analyze", "shop"])
    run_id = capsys.readouterr().out.split()[-2]

    out = tmp_path / "synthetic.sqlite"
    assert main.run(["generate", run_id, "--seed", "4", "--out", str(out)]) == 0
    captured = capsys.readouterr()
    dataset_id = captured.out.strip()
    record = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert record["id"] == dataset_id
    assert record["config"]["seed"] == 4
    assert "not a privacy guarantee" in captured.err

    lines = _log_lines(tmp_path, "generate")
    assert [line["event"] for line in lines] == [
        "command.started",
        "generation.started",
        "generation.graph_read",
        "generation.completed",
        "command.completed",
    ]
    assert len({line["trace_id"] for line in lines}) == 1
    # Every Relationship in the copy is counted by why the graph let it be used.
    assert sum(lines[2]["relationships_by_use"].values()) == len(record["relationships"])
    assert lines[3]["privacy_warning_count"] == len(record["privacy_risk"]["warnings"])
    assert record["trace_id"] == lines[0]["trace_id"]
    assert "baseline" in lines[3]["phase_ms"]

    # Without the baseline, the same rows and the same measurements of them (S3.6).
    bare = tmp_path / "bare.sqlite"
    assert main.run(["generate", run_id, "--seed", "4", "--no-baseline", "--out", str(bare)]) == 0
    short_id = capsys.readouterr().out.strip()
    short = json.loads(bare.with_suffix(".json").read_text(encoding="utf-8"))
    assert record["baseline_fidelity"] is not None
    assert short["baseline_fidelity"] is None
    for field in ("sha256", "config", "fidelity", "privacy_risk", "charts"):
        assert short[field] == record[field], field
    logs = [p.read_text(encoding="utf-8") for p in (tmp_path / "logs").glob("*-generate-*.jsonl")]
    assert sorted('"baseline":' in text for text in logs) == [False, True]  # the phase ran once
    assert main.run(["dataset", "report", short_id, "--out", str(tmp_path / "page")]) == 0
    capsys.readouterr()
    assert main.run(["generate", run_id, "--out", str(out)]) == 1
    assert "never overwritten" in capsys.readouterr().err
    parquet = tmp_path / "parquet"
    assert main.run(["generate", run_id, "--out-format", "parquet", "--out", str(parquet)]) == 0
    assert (parquet / "manifest.json").is_file()
    assert main.run(["generate", run_id, "--out-format", "postgresql"]) == 1
    assert "needs the new database's URL" in capsys.readouterr().err
    scaled = tmp_path / "scaled.sqlite"
    command = ["generate", run_id, "--scale", "3", "--keep", "main.owner", "--out", str(scaled)]
    assert main.run(command) == 0
    assert "Scale 3; source row counts kept for main.owner." in capsys.readouterr().err
    config = json.loads(scaled.with_suffix(".json").read_text(encoding="utf-8"))["config"]
    assert (config["scale"], config["table_rules"]["main.owner"]) == (
        3,
        {"rule": "keep", "reason": "keep_option"},
    )
    assert main.run(["generate", run_id, "--keep", "main.nope"]) == 1
    assert "main.nope" in capsys.readouterr().err
    assert main.run(["generate", run_id, "--scale", "2", "--max-rows", "10"]) == 1
    assert "raise --max-rows" in capsys.readouterr().err

    reports = tmp_path / "reports"
    assert main.run(["dataset", "report", dataset_id, "--out", str(reports)]) == 0
    assert capsys.readouterr().out.split() == [
        str(reports / "dataset.json"),
        str(reports / "dataset.html"),
    ]
    assert json.loads((reports / "dataset.json").read_text(encoding="utf-8")) == record
    assert main.run(["dataset", "report", str(uuid.uuid4())]) == 1
    assert "No SyntheticDataset" in capsys.readouterr().err


@pytest.fixture(params=["memory", "file", pytest.param("postgres", marks=pytest.mark.postgres)])
def backend(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """App state in memory, as `app_state` sets it, in the local file, or in a migrated PostgreSQL.
    The file holds Schema Archaeologist's only."""
    if request.param == "file":
        file = api.connect_file(tmp_path / "state" / "state.db")
        monkeypatch.setattr(main, "adapters", lambda: file)
    if request.param == "postgres":
        url: str = request.getfixturevalue("postgres_url")
        config = Config(Path(__file__).parents[3] / "alembic.ini")
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.upgrade(config, "head")
        adapters, datasets = api.connect(url), mirage.connect(url)
        monkeypatch.setattr(main, "adapters", lambda: adapters)
        monkeypatch.setattr(main, "datasets", lambda: datasets)


def test_lists_are_newest_first_filtered_and_hold_no_password(
    backend: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    secret = "hunter2-very-secret"  # noqa: S105
    monkeypatch.setenv("LISTED_PASSWORD", secret)
    path = _shop(tmp_path / "shop.db")
    main.run(["source", "add", "listed", f"sqlite:///{path.as_posix()}"])
    main.run(["snapshot", "take", "listed"])
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE vet (vet_id INTEGER PRIMARY KEY)")
    connection.close()
    main.run(["snapshot", "take", "listed"])
    main.run(["analyze", "listed"])
    captured = capsys.readouterr()
    run_id = captured.out.split()[-2]
    counts = re.search(r"(\d+) Keys, (\d+) Relationships, (\d+) Findings", captured.err)
    assert counts is not None
    main.run(["generate", run_id, "--out", str(tmp_path / "copy.sqlite")])
    captured = capsys.readouterr()
    dataset_id = captured.out.strip()
    warnings = re.search(r"(\d+) privacy-risk warnings", captured.err)
    assert warnings is not None
    url = "postgresql://reader@127.0.0.1/pagila"
    password_env = ["--password-env", "LISTED_PASSWORD"]
    main.run(["source", "add", "listed-pg", f"{url}?sslpassword={secret}", *password_env])
    capsys.readouterr()

    def listed(*args: str) -> list[dict[str, Any]]:
        assert main.run([*args, "--json"]) == 0
        out = capsys.readouterr().out
        assert secret not in out
        rows: list[dict[str, Any]] = json.loads(out)
        return rows

    sources = [s for s in listed("source", "list") if s["name"].startswith("listed")]
    assert [(s["name"], s["kind"], s["url"]) for s in sources] == [
        ("listed-pg", "postgresql", url),
        ("listed", "sqlite", f"sqlite:///{path.as_posix()}"),
    ]
    assert main.run(["source", "list"]) == 0
    out = capsys.readouterr().out
    assert out.split()[:5] == ["name", "kind", "url", "created", "production"]
    assert secret not in out

    snapshots = listed("snapshot", "list", "--source", "listed")
    assert [(s["source"], s["assets"], s["unchanged"]) for s in snapshots] == [
        ("listed", 3, False),
        ("listed", 2, False),
    ]
    assert listed("run", "list", "--source", "listed") == [
        {
            "id": run_id,
            "source": "listed",
            "snapshot": snapshots[0]["id"],
            "model": main.adapters().model.version,
            "status": "completed",
            "keys": int(counts[1]),
            "relationships": int(counts[2]),
            "findings": int(counts[3]),
            "code_commit": COMMIT,
        }
    ]
    assert listed("dataset", "list", "--run", run_id) == [
        {
            "id": dataset_id,
            "run": run_id,
            "series": None,
            "seed": 0,
            "generator": "gaussian_copula",
            "rows": 39,
            "privacy_warnings": int(warnings[1]),
            "code_commit": COMMIT,
        }
    ]
    assert listed("run", "list", "--source", "listed-pg") == []
    assert listed("dataset", "list", "--run", str(uuid.uuid4())) == []
    assert main.run(["snapshot", "list", "--source", "nope"]) == 1
    assert "No source named 'nope'" in capsys.readouterr().err

    # `snapshot take` never stores an unchanged structure; a repeat shows how one would list.
    wired = main.adapters()
    latest = api.get_snapshot(wired, uuid.UUID(snapshots[0]["id"]))
    wired.snapshots.add(
        latest.model_copy(update={"id": uuid.uuid4(), "taken_at": datetime.now(UTC)})
    )
    assert [s["unchanged"] for s in listed("snapshot", "list", "--source", "listed")] == [
        True,
        False,
        False,
    ]


def test_generate_into_a_series_lists_and_diffs_its_versions(
    backend: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    name, series = f"versioned-{uuid.uuid4().hex[:8]}", f"nightly-{uuid.uuid4().hex[:8]}"
    path = _shop(tmp_path / "shop.db")
    main.run(["source", "add", name, f"sqlite:///{path.as_posix()}"])
    main.run(["snapshot", "take", name])
    main.run(["analyze", name])
    run_id = capsys.readouterr().out.split()[-2]
    ids = []
    for seed in (0, 1):
        out = tmp_path / f"seed{seed}.sqlite"
        args = ["generate", run_id, "--seed", str(seed), "--out", str(out), "--series", series]
        assert main.run(args) == 0
        captured = capsys.readouterr()
        ids.append(captured.out.strip())
        assert f"Series {series}: " in captured.err
    assert f"parent {ids[0]}." in captured.err

    assert main.run(["dataset", "list", "--series", series, "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [(r["id"], r["series"], r["seed"]) for r in rows] == [
        (ids[1], series, 1),
        (ids[0], series, 0),
    ]
    assert main.run(["dataset", "diff", *ids]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert f"parent: none -> {ids[0]}" in lines
    assert lines[lines.index("config:") + 1] == "  seed: 0 -> 1"
    assert "rows: 39" in lines
    assert main.run(["dataset", "diff", ids[0], str(uuid.uuid4())]) == 1
    assert "No SyntheticDataset" in capsys.readouterr().err
    assert main.run(["generate", run_id, "--series", "no/slash"]) == 1
    assert "series name" in capsys.readouterr().err


def _tiny_chinook(source: Path | None = None) -> autopsy.Chinook:
    lines = [(i, (i - 1) // 2 + 1, i % 5 + 1, 0.99, 1) for i in range(1, 41)]
    return autopsy.Chinook(
        {
            "customers": (
                ("CustomerId", "Country", "Company", "SupportRepId"),
                [(1, "X", None, 1)],
            ),
            "tracks": (
                ("TrackId", "GenreId", "Composer", "Milliseconds", "UnitPrice"),
                [(i, 1, None, 1000, 0.99) for i in range(1, 6)],
            ),
            "invoices": (
                ("InvoiceId", "CustomerId", "InvoiceDate", "Total"),
                [(i, 1, "2025-01-01 00:00:00", 1.98) for i in range(1, 21)],
            ),
            "invoice_lines": (
                ("InvoiceLineId", "InvoiceId", "TrackId", "UnitPrice", "Quantity"),
                lines,
            ),
        }
    )


class _Faithful:
    """A NarrationModel that answers with one plain statement per top Suspect."""

    temperature = 0.0

    def __init__(self, leading: str | None = None) -> None:
        self._leading = leading

    def answer(self, prompt: Any) -> autopsy.ModelReply:
        statements = [
            {
                "suspect": node,
                "events": sorted(prompt.cited[node])[:1],
                "finding": "It failed.",
                "consequence": "The run failed.",
            }
            for node in prompt.top
        ]
        text = json.dumps(
            {"leading_cause": self._leading or prompt.top[0], "statements": statements}
        )
        return autopsy.ModelReply(text, "fake", "sha256:fake", 1)


class _Down:
    temperature = 0.0

    def answer(self, prompt: Any) -> autopsy.ModelReply:
        raise autopsy.ModelUnavailableError("Ollama is not reachable at http://127.0.0.1:11434.")


def test_autopsy_split_writes_one_file_per_workflow_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(autopsy, "chinook", _tiny_chinook)
    runs = tmp_path / "runs"
    assert (
        main.run(["autopsy", "simulate", "--scenario", "job-error-report", "--out", str(runs)]) == 0
    )
    files = sorted(runs.glob("*.jsonl"))
    combined = tmp_path / "openlineage.jsonl"
    combined.write_bytes(b"".join(p.read_bytes() for p in files))
    capsys.readouterr()

    out = tmp_path / "split"
    assert main.run(["autopsy", "split", str(combined), "--out", str(out)]) == 0
    written = capsys.readouterr().out.split()
    assert len(written) == len(files) == 8
    # Lines are kept as received; a "\r" before "\n" is dropped.
    original = sorted(p.read_bytes().replace(b"\r\n", b"\n") for p in files)
    assert sorted(Path(p).read_bytes() for p in written) == original
    assert main.run(["autopsy", "split", str(combined), "--out", str(out)]) == 1  # never overwrites


def test_autopsy_simulate_ingest_and_investigate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(autopsy, "chinook", _tiny_chinook)
    out = tmp_path / "runs"
    argv = ["autopsy", "simulate", "--scenario", "job-error-report", "--out", str(out)]

    assert main.run(argv) == 0
    assert capsys.readouterr().out.strip() == str(out / "failing.jsonl")
    assert len(list(out.glob("healthy-*.jsonl"))) == 7
    assert main.run(argv) == 1
    (tmp_path / "file").write_text("", encoding="utf-8")
    argv[-1] = str(tmp_path / "file")
    assert main.run(argv) == 1
    assert "not an empty directory" in capsys.readouterr().err
    capsys.readouterr()

    assert main.run(["autopsy", "ingest", str(out / "failing.jsonl")]) == 0
    printed = capsys.readouterr()
    failing = str(uuid.UUID(printed.out.strip()))
    assert "FAIL" in printed.err
    assert main.run(["autopsy", "ingest", str(out / "failing.jsonl")]) == 1
    assert "already stored" in capsys.readouterr().err
    logged = "".join(p.read_text("utf-8") for p in (tmp_path / "logs").glob("*-autopsy-ingest-*"))
    assert '"event": "ingest.completed"' in logged
    assert "connection reset" not in logged  # the job-error scenario's errorMessage

    assert main.run(["autopsy", "investigate", failing]) == 1
    assert "at least 5 healthy runs" in capsys.readouterr().err
    healthy = []
    for path in sorted(out.glob("healthy-*.jsonl")):
        assert main.run(["autopsy", "ingest", str(path)]) == 0
        healthy.append(capsys.readouterr().out.strip())
    assert main.run(["autopsy", "investigate", failing]) == 0
    printed = capsys.readouterr()
    investigation = str(uuid.UUID(printed.out.strip()))
    assert "7 healthy runs compared" in printed.err
    assert "1. job:build_revenue_report  job_error  score 1.00" in printed.err
    report = tmp_path / "report"
    assert main.run(["autopsy", "report", investigation, "--out", str(report)]) == 0
    assert capsys.readouterr().out.split() == [
        str(report / "investigation.json"),
        str(report / "investigation.html"),
    ]
    assert main.run(["autopsy", "report", failing]) == 1  # a WorkflowRun id, not an Investigation's
    assert "No Investigation" in capsys.readouterr().err

    assert main.run(["autopsy", "investigations", "--json"]) == 0
    (listed,) = json.loads(capsys.readouterr().out)
    assert (listed["id"], listed["workflow_run"]) == (investigation, failing)
    assert listed["code_commit"] == COMMIT
    assert (listed["workflow"], listed["top_suspect"], listed["failure_class"]) == (
        "datafoundry.autopsy.chinook/chinook_daily",
        "job:build_revenue_report",
        "job_error",
    )

    assert main.run(["autopsy", "incidents", "datafoundry.autopsy.chinook"]) == 0
    printed = capsys.readouterr()
    assert "1 incidents from 1 investigated failures; window 3 consecutive runs" in printed.err
    (line,) = printed.out.splitlines()
    assert line.startswith("chinook_daily  job:build_revenue_report  job_error  1 failures  ")
    assert line.endswith(investigation)
    assert main.run(["autopsy", "incidents", "elsewhere"]) == 1
    assert "No WorkflowRun in that namespace" in capsys.readouterr().err
    verdict = ["autopsy", "verdict", investigation, "job:build_revenue_report"]
    assert main.run([*verdict, "accept", "--by", "ana", "--note", "the report"]) == 0
    uuid.UUID(capsys.readouterr().out.strip())
    assert main.run([*verdict, "maybe"]) != 0
    assert "accept or reject" in capsys.readouterr().err
    assert main.run(["autopsy", "report", investigation, "--out", str(tmp_path / "judged")]) == 0
    capsys.readouterr()
    assert "accepted by ana" in (tmp_path / "judged" / "investigation.html").read_text("utf-8")
    assert main.run(["autopsy", "investigate", healthy[-1]]) == 0
    printed = capsys.readouterr()
    assert "No anomaly found." in printed.err
    calm = printed.out.strip()

    assert main.run(["autopsy", "recovery-plan", investigation]) == 0
    printed = capsys.readouterr()
    uuid.UUID(printed.out.strip())
    assert autopsy.UNCHECKED in printed.err
    assert "1. job:build_revenue_report  Fix the error that stopped this Job" in printed.err
    assert main.run(["autopsy", "recovery-plan", calm]) == 0
    printed = capsys.readouterr()
    uuid.UUID(printed.out.strip())
    assert "No plan. The Investigation found no anomaly." in printed.err
    assert main.run(["autopsy", "recovery-plan", failing]) == 1

    monkeypatch.setattr(main, "autopsy_narrator", lambda model: _Faithful())
    assert main.run(["autopsy", "narrate", investigation]) == 0
    printed = capsys.readouterr()
    uuid.UUID(printed.out.strip())
    assert "job:build_revenue_report: It failed." in printed.err
    assert main.run(["autopsy", "narrate", calm]) == 1
    assert "nothing to narrate" in capsys.readouterr().err
    monkeypatch.setattr(main, "autopsy_narrator", lambda model: _Faithful(leading="job:x"))
    assert main.run(["autopsy", "narrate", investigation]) == 1
    printed = capsys.readouterr()
    uuid.UUID(printed.out.strip())  # stored, as failed
    assert "Narration rejected (contradicts_ranking" in printed.err
    monkeypatch.setattr(main, "autopsy_narrator", lambda model: _Down())
    assert main.run(["autopsy", "narrate", investigation]) == 1
    assert "not reachable" in capsys.readouterr().err
    assert main.run(["autopsy", "investigate", "not-an-id"]) == 2
    logged = "".join(
        p.read_text("utf-8") for p in (tmp_path / "logs").glob("*-autopsy-investigate-*")
    )
    assert '"event": "investigation.completed"' in logged
    assert "connection reset" not in logged


def test_autopsy_eval_writes_its_reports_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(autopsy, "chinook", _tiny_chinook)
    manifest = autopsy.load_scenarios()
    small = manifest.model_copy(
        update={"magnitudes": {"severe": 0.75}, "scenarios": (manifest.get("job-error-report"),)}
    )
    monkeypatch.setattr(autopsy, "load_scenarios", lambda workflow: small)
    out = tmp_path / "eval"

    assert main.run(["autopsy", "eval", "--out", str(out)]) == 0
    printed = capsys.readouterr()
    assert printed.out.strip() == str(out / "autopsy_evaluation.json")
    assert "AC@1 1.00" in printed.err
    assert (out / "autopsy_evaluation.html").exists()
    assert main.run(["autopsy", "eval", "--out", str(out)]) == 1
    assert "never overwritten" in capsys.readouterr().err


def test_the_autopsy_check_step_is_off_unless_asked_for(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[bool] = []

    def stop(*_: object, check_step: bool, **__: object) -> None:
        asked.append(check_step)
        raise ValueError("far enough")

    monkeypatch.setattr(autopsy, "chinook", _tiny_chinook)
    monkeypatch.setattr(autopsy, "_simulate", stop)
    monkeypatch.setattr(autopsy, "_evaluate", stop)
    simulate = ["autopsy", "simulate", "--scenario", "broken-refs-sales"]
    for group in (simulate, ["autopsy", "eval"]):
        argv = [*group, "--out", str(tmp_path / "out")]
        assert (main.run(argv), main.run([*argv, "--check-step"])) == (1, 1)

    assert asked == [False, True, False, True]


def test_serve_listens_on_127_0_0_1_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **options: calls.append(options))

    assert main.run(["serve", "--port", "8123"]) == 0
    assert (calls[0]["host"], calls[0]["port"]) == ("127.0.0.1", 8123)
    assert [line["event"] for line in _log_lines(tmp_path, "serve")] == [
        "command.started",
        "command.completed",
    ]
    assert main.run(["serve", "--host", "0.0.0.0"]) == 2  # noqa: S104
    assert main.run(["serve", "--port", "0"]) == 2
    assert len(calls) == 1


def test_contract_run_refuses_a_service_off_this_machine(
    capsys: pytest.CaptureFixture[str],
) -> None:
    without_flag = ["contract", "run", "--target", "http://127.0.0.1:9", "--spec", "s.json"]
    off_machine = ["contract", "run", "--target", "http://192.0.2.1", "--spec", "s.json"]

    assert main.run(without_flag) == 1
    assert "--allow-local" in capsys.readouterr().err
    assert main.run([*off_machine, "--allow-local"]) == 1
    assert "not loopback" in capsys.readouterr().err
    assert main.run(["contract", "run", "--defect", "no_such_defect"]) == 1
    assert "unknown defects" in capsys.readouterr().err


def test_contract_replay_needs_a_stored_violation(capsys: pytest.CaptureFixture[str]) -> None:
    assert main.run(["contract", "replay", "not-an-id"]) == 2
    assert "is not a Violation ID" in capsys.readouterr().err
    assert main.run(["contract", "replay", "6f1c2a8e-0000-4000-8000-000000000000"]) == 1
    assert "No Violation" in capsys.readouterr().err


def test_contract_report_needs_a_stored_run(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert main.run(["contract", "report", "not-an-id"]) == 2
    assert "is not a ContractRun ID" in capsys.readouterr().err
    unknown = [
        "contract",
        "report",
        "6f1c2a8e-0000-4000-8000-000000000000",
        "--out",
        str(tmp_path / "r"),
    ]
    assert main.run(unknown) == 1
    assert "No ContractRun" in capsys.readouterr().err
    assert not (tmp_path / "r").exists()


def test_contract_verdict_is_recorded_on_a_stored_violation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runs = main.contract_store()
    violation = contract.Violation(
        check="not_a_server_error",
        code="ST101",
        method="GET",
        path="/books",
        message="Server error",
        reproduction=(contract.RecordedRequest(method="GET", url="http://x/books", headers={}),),
        response=contract.ResponseSummary(status_code=500, content_type=None),
    )
    run = contract.ContractRun(
        id=uuid.uuid4(),
        trace_id="t" * 32,
        started_at=datetime.now(UTC),
        spec="openapi.json",
        contract_sha256="a" * 64,
        target="sample",
        base_url="http://127.0.0.1:9000",
        defects=(),
        settings=contract.RunSettings(
            seed=0,
            destructive=True,
            max_requests=None,
            max_time_s=None,
            rate_per_s=None,
            auth_header_env=None,
        ),
        engine_version="4.35.0",
        cut_short=False,
        requests=1,
        elapsed_s=0.1,
        violations=(violation,),
    )
    runs.add(run, "{}")
    found = str(contract.violation_id(run.id, violation))

    assert main.run(["contract", "verdict", found, "maybe"]) == 2
    assert main.run(["contract", "verdict", str(uuid.uuid4()), "accept"]) == 1
    assert "No Violation" in capsys.readouterr().err
    assert main.run(["contract", "verdict", found, "accept", "--by", "ana", "--note", "Bug"]) == 0
    printed = capsys.readouterr().out.strip()
    (verdict,) = runs.verdicts(run.id)
    assert printed == str(verdict.id)
    assert (verdict.decision, verdict.decided_by, verdict.note) == ("accept", "ana", "Bug")


def test_intent_compile_approve_run_and_report(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with sqlite3.connect(music_db) as connection:
        connection.executemany(
            "INSERT INTO artist VALUES (?, ?)",
            [(1, "AC/DC"), (2, "Accept"), (3, "<b>Aerosmith</b>")],
        )
    connection.close()
    assert main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"]) == 0
    assert main.run(["snapshot", "take", "music"]) == 0
    capsys.readouterr()
    written = tmp_path / "artists.yaml"
    written.write_text(
        "source: music\nsteps:\n"
        "  - {name: a, op: read, table: main.artist}\n"
        "  - {name: s, op: sort, input: a, by: [{column: name, descending: true}]}\n"
        "  - {name: e, op: export, input: s, folder: artists, format: csv}\n"
        "  - {name: d, op: export, input: s, folder: database, format: sqlite}\n",
        encoding="utf-8",
    )

    assert main.run(["intent", "compile", "--source", "other", "--file", str(written)]) == 2
    assert main.run(["intent", "compile", "--source", "music", "--file", str(written)]) == 0
    out = capsys.readouterr().out
    plan_id = out.split()[1].rstrip(",")
    assert " 1. a: read main.artist  -> artist_id, name" in out
    assert f"Needs approval: datafoundry intent approve {plan_id}" in out

    exports = tmp_path / "exports"
    assert main.run(["intent", "run", plan_id, "--out", str(exports)]) == 1
    assert "approval_missing" in capsys.readouterr().err
    assert main.run(["intent", "approve", plan_id, "--by", "ana"]) == 0
    assert "by ana" in capsys.readouterr().err
    assert main.run(["intent", "run", plan_id, "--out", str(exports)]) == 0
    captured = capsys.readouterr()
    run_id = captured.out.split()[-1]
    assert captured.out.splitlines()[1].split() == ["2", "Accept"]  # by name, descending
    assert f"Code commit: {COMMIT}" in captured.err
    assert (
        (exports / "artists" / "data.csv").read_text(encoding="utf-8").startswith("artist_id,name")
    )
    saved = sqlite3.connect(exports / "database" / "data.sqlite")
    assert saved.execute("SELECT count(*) FROM data WHERE name = 'AC/DC'").fetchone() == (1,)
    saved.close()
    assert (tmp_path / "intent-runs").is_dir()

    assert main.run(["intent", "report", run_id, "--out", str(tmp_path / "report")]) == 0
    assert (tmp_path / "report" / "plan_run.html").is_file()
    assert main.run(["intent", "plan", plan_id, "--out", str(tmp_path / "plan")]) == 0
    assert "&lt;b&gt;" not in (tmp_path / "plan" / "plan.html").read_text(encoding="utf-8")
    capsys.readouterr()
    assert main.run(["intent", "plan", plan_id]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"Plan {plan_id}, SHA-256 ")
    assert out.endswith("Approved by ana.\n")


def test_a_failed_plan_run_is_investigated_from_its_openlineage_events(
    music_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def add(*rows: tuple[int, str]) -> None:
        with sqlite3.connect(music_db) as connection:
            connection.executemany("INSERT INTO artist VALUES (?, ?)", rows)
        connection.close()

    add((1, "AC/DC"), (2, "Accept"))
    assert main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"]) == 0
    assert main.run(["snapshot", "take", "music"]) == 0
    capsys.readouterr()
    written = tmp_path / "positive.yaml"
    written.write_text(
        "source: music\nsteps:\n"
        "  - {name: a, op: read, table: main.artist}\n"
        "  - {name: ok, op: check, input: a, rule: range, column: artist_id, min: 1}\n"
        "  - {name: n, op: aggregate, input: ok, measures: [{name: n, function: count}]}\n",
        encoding="utf-8",
    )
    assert main.run(["intent", "compile", "--source", "music", "--file", str(written)]) == 0
    plan_id = capsys.readouterr().out.split()[1].rstrip(",")

    def run_and_ingest(number: int) -> str:
        main.run(["intent", "run", plan_id])
        run_id = capsys.readouterr().out.split()[-1]
        report = tmp_path / f"report-{number}"
        assert main.run(["intent", "report", run_id, "--out", str(report)]) == 0
        assert main.run(["autopsy", "ingest", str(report / "openlineage.jsonl")]) == 0
        return capsys.readouterr().out.split()[-1]

    healthy = [run_and_ingest(number) for number in range(5)]  # the fewest Autopsy compares with
    add((-1, "<b>Nobody</b>"))
    failing = run_and_ingest(5)
    lines = (tmp_path / "report-5" / "openlineage.jsonl").read_text(encoding="utf-8")
    assert "Nobody" not in lines  # no value read from the source
    assert '"message": "check_failed: the range check found 1 rows"' in lines
    assert failing not in healthy
    assert main.run(["autopsy", "investigate", failing]) == 0
    investigation = capsys.readouterr().out.split()[-1]
    report = tmp_path / "investigation"
    assert main.run(["autopsy", "report", investigation, "--out", str(report)]) == 0
    found = json.loads((report / "investigation.json").read_text(encoding="utf-8"))
    assert found["investigation"]["suspects"][0]["node"].endswith("ok")


def test_intent_eval_needs_northwind_and_never_overwrites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATAFOUNDRY_BENCHMARK_DATABASE_URL", raising=False)
    assert main.run(["intent", "eval", "--out", str(tmp_path / "new")]) == 1
    assert main.run(["intent", "eval", "--out", str(tmp_path)]) == 1
    assert not (tmp_path / "new").exists()


class _Writes:
    """Intent Compiler's RequestModel: one fixed answer."""

    model = "qwen3:8b"
    digest = "d" * 64
    temperature = 0.0

    def __init__(self, answer: dict[str, Any]) -> None:
        self.text = json.dumps(answer)

    def answer(self, prompt: Any) -> intent.ModelReply:
        return intent.ModelReply(self.text, self.model, self.digest, 5)


class _IntentDown(_Writes):
    def answer(self, prompt: Any) -> intent.ModelReply:
        raise intent.ModelUnavailableError("Ollama at http://127.0.0.1:11434 is not reachable.")


def test_intent_compile_from_a_request_needs_approval_and_survives_ollama_down(
    music_db: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main.run(["source", "add", "music", f"sqlite:///{music_db.as_posix()}"]) == 0
    assert main.run(["snapshot", "take", "music"]) == 0
    capsys.readouterr()
    steps = [{"name": "a", "op": "read", "table": "main.artist"}]
    answer = {"answer": "intent", "intent": {"source": "music", "steps": steps}}
    monkeypatch.setattr(main, "intent_model", lambda model, timeout_s: _Writes(answer))
    ask = ["intent", "compile", "--source", "music", "--request", "All artists."]
    assert main.run(ask) == 0
    captured = capsys.readouterr()
    assert "qwen3:8b answered in 5 ms." in captured.err
    assert "Needs approval: datafoundry intent approve" in captured.out

    refusal = {"answer": "refuse", "reason_class": "out_of_scope", "reason": "It deletes."}
    monkeypatch.setattr(main, "intent_model", lambda model, timeout_s: _Writes(refusal))
    assert main.run(ask) == 1
    assert "The model refused (out_of_scope): It deletes." in capsys.readouterr().err

    monkeypatch.setattr(main, "intent_model", lambda model, timeout_s: _IntentDown(answer))
    assert main.run(ask) == 1
    assert "Ollama is not reachable" in capsys.readouterr().err
    assert main.run(["intent", "compile", "--source", "music"]) == 2


def test_intent_eval_with_ollama_down_writes_nothing(
    music_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "intent_model", lambda model, timeout_s: _IntentDown({}))
    out = tmp_path / "eval"
    assert main.run(["intent", "eval", "--sqlite", str(music_db), "--out", str(out)]) == 1
    assert not out.exists()


@pytest.mark.parametrize(
    "options", [["--holdout"], ["--sqlite-chinook", "music"], ["--holdout", "--reference"]]
)
def test_intent_eval_opens_no_holdout_without_both_copies(
    options: list[str],
    music_db: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("an evaluation ran")

    for name in ("evaluate_front_end", "evaluate_holdout", "evaluate_reference"):
        monkeypatch.setattr(intent, name, never)
    given = [str(music_db) if option == "music" else option for option in options]
    out = tmp_path / "eval"
    command = ["intent", "eval", "--sqlite", str(music_db), "--out", str(out), *given]
    assert main.run(command) == 1
    assert "--sqlite-chinook" in capsys.readouterr().err
    assert not out.exists()


def test_names_from_producers_are_shown_escaped() -> None:
    """A job name may hold terminal control sequences (an OSC 52 clipboard write here)."""
    hostile = "job:x\x1b]52;c;aGk=\x07\nfake line"

    assert main._shown(hostile) == repr(hostile)
    assert "\x1b" not in main._shown(hostile)
    assert main._shown("job:join_sales") == "job:join_sales"


def test_list_tables_show_names_escaped(capsys: pytest.CaptureFixture[str]) -> None:
    """Every list printed as a table escapes a cell such as a namespace from a producer."""
    main._print_rows([{"workflow": "ns\x1b[2J", "top": "job:a"}], as_json=False)
    printed = capsys.readouterr().out
    assert "\x1b" not in printed
    assert repr("ns\x1b[2J") in printed
