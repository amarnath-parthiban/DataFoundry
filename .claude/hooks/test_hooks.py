import importlib.util
import io
import json
from pathlib import Path
from types import ModuleType

import pytest


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load("guard")
pr_created = _load("pr_created")

SHA = "f1d6fc1cdb3d935c827fca3757de9fc47ee447e0"


@pytest.mark.parametrize(
    "command",
    [
        "gh pr merge 24",
        "gh pr merge 24 --squash",
        f"gh pr merge 24 --merge --match-head-commit {SHA}",
        "cat .env",
        "cd /c/repo && type .env",
        "head -3 /c/Users/x/DataFoundry/.env",
        "Get-Content .env",
        "grep PASSWORD .env",
        "set -a; . ./.env; set +a",
        "source .env && pytest",
        "echo $POSTGRES_PASSWORD",
        'export URL="postgresql://u:${POSTGRES_PASSWORD}@127.0.0.1/db"',
        "Write-Output $env:POSTGRES_PASSWORD",
        "uv run python x.py; cat .env",
        "python - <<'EOF'\nprint(1)\nEOF",
        "uv run python - <<'EOF'\nprint(1)\nEOF",
        "cat > patch.py <<'EOF'\nx = 1\nEOF",
        "cat >> notes.md << EOF\nline\nEOF",
        "tee -a notes.md <<EOF\nline\nEOF",
        "@'\nprint(1)\n'@ | python -",
    ],
)
def test_refused(command: str) -> None:
    assert guard.reason(command)


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr merge 24 --squash --match-head-commit {SHA}",
        "cut -d= -f1 .env",
        "grep -o '^[A-Z_]*=' .env",
        "grep -c . .env",
        "git check-ignore -v .env .claude/launch.json",
        'uv run python "C:/tmp/run_verify.py" "C:/repo/.env" . "C:/tmp/verify.log"',
        "cat .env.example",
        "ls tests/fixtures/foo.env",
        "git commit -m \"$(cat <<'EOF'\nMessage\nEOF\n)\"",
        "uv run python scripts/verify.py",
        "gh pr view 24 --json state",
    ],
)
def test_allowed(command: str) -> None:
    assert guard.reason(command) is None


def test_pr_create_waits_for_the_fast_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    denied: list[str] = []
    monkeypatch.setattr(guard, "failing_checks", lambda cwd: ["`ruff check`:\nE501"])
    monkeypatch.setattr(guard, "_deny", denied.append)
    payload = {"tool_input": {"command": "gh pr create --fill"}, "cwd": "."}
    monkeypatch.setattr("sys.stdin", _stdin(payload))
    guard.main()
    assert "ruff check" in denied[0]


def test_pr_created_asks_for_auto_fix() -> None:
    url = "https://github.com/owner/repo/pull/24"
    text = pr_created.instruction("gh pr create --fill", json.dumps({"stdout": url + "\n"}))
    assert text is not None
    assert url in text
    assert "set_monitor" in text
    assert pr_created.instruction("gh pr view 24", url) is None
    assert pr_created.instruction("gh pr create --fill", "no url") is None


def _stdin(payload: object) -> object:
    return io.StringIO(json.dumps(payload))
