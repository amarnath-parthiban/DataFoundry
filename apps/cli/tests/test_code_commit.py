"""Which commit a stored run names, read from real Git repositories (roadmap item S0.2)."""

import json
import shutil
import sqlite3
import subprocess
import uuid
from pathlib import Path

import pytest

from datafoundry_cli import main
from datafoundry_cli.code_commit import code_commit
from schema_archaeologist import api


def _git(repository: Path, *arguments: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    done = subprocess.run(  # noqa: S603 - fixed test arguments
        ["git", "-C", str(repository), *identity, "-c", "commit.gpgsign=false", *arguments],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def source_file(tmp_path: Path) -> Path:
    """A source file in a checkout with one commit."""
    file = tmp_path / "checkout" / "apps" / "tool.py"
    file.parent.mkdir(parents=True)
    file.write_text("one\n")
    repository = file.parents[1]
    _git(repository, "init", "--quiet")
    _git(repository, "add", ".")
    _git(repository, "commit", "--quiet", "-m", "one")
    return file


def test_runs_from_two_commits_store_two_values_and_an_older_run_none(
    source_file: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    adapters = api.in_memory()
    monkeypatch.setattr(main, "adapters", lambda: adapters)
    monkeypatch.setattr(main, "code_commit", lambda: code_commit(source_file))
    monkeypatch.setenv("DATAFOUNDRY_LOG_DIR", str(tmp_path / "logs"))
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE pet (pet_id INTEGER PRIMARY KEY)")
    connection.close()
    source = api.add_source(adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    older = api.analyze(adapters, source, None, trace_id="a" * 32)

    def analyzed() -> str | None:
        assert main.run(["analyze", "shop"]) == 0
        run_id = uuid.UUID(capsys.readouterr().out.split()[0])
        return api.get_run(adapters, run_id).metadata.code_commit

    first_commit = _git(source_file.parent, "rev-parse", "HEAD")
    first = analyzed()
    source_file.write_text("two\n")
    _git(source_file.parent, "commit", "--quiet", "-am", "two")
    second_commit = _git(source_file.parent, "rev-parse", "HEAD")
    second = analyzed()

    assert first_commit != second_commit
    assert (first, second) == (first_commit, second_commit)
    assert main.run(["run", "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [run["code_commit"] for run in listed] == [second, first, "not recorded"]
    assert listed[2]["id"] == str(older.id)


def test_changed_and_new_code_files_are_marked_but_not_other_files(source_file: Path) -> None:
    repository = source_file.parents[1]
    commit = _git(repository, "rev-parse", "HEAD")
    (repository / "notes.txt").write_text("a result written into the checkout\n")
    assert code_commit(source_file) == commit

    source_file.write_text("changed\n")
    assert code_commit(source_file) == f"{commit}-dirty"

    source_file.write_text("one\n")
    assert code_commit(source_file) == commit
    (source_file.parent / "new.py").write_text("new\n")
    assert code_commit(source_file) == f"{commit}-dirty"


def test_nothing_is_recorded_without_a_checkout_or_git(
    source_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alone = tmp_path / "alone.py"
    alone.write_text("")
    assert code_commit(alone) is None

    # An installed copy inside someone else's repository must not name that repository's commit.
    installed = source_file.parent / "site-packages" / "tool.py"
    installed.parent.mkdir()
    installed.write_text("")
    assert code_commit(installed) is None

    # What Windows finds first when a data folder holds a git.exe.
    monkeypatch.setattr(shutil, "which", lambda _: ".\\git.EXE")
    assert code_commit(source_file) is None
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert code_commit(source_file) is None
