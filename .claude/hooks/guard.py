"""PreToolUse hook for Bash and PowerShell: enforce the project's command rules.

- `gh pr merge` must squash and pin the head commit (`--squash --match-head-commit <sha>`).
- Never print `.env`: no reading, sourcing or `$POSTGRES_PASSWORD` expansion in a command.
- Patch scripts are written with the Write tool, not as heredocs.
- `gh pr create` runs only when `ruff check`, `ruff format --check` and `lint-imports` pass.

Matching is on the command text, so it lowers the risk of a mistake; it cannot rule one out.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

_MERGE = re.compile(r"\bgh\s+pr\s+merge\b")
_CREATE = re.compile(r"\bgh\s+pr\s+create\b")
# `.env` as a path of its own: not `.env.example`, `foo.env` or `CLAUDE_ENV`.
_ENV_FILE = re.compile(r"""(?:^|[\s"'/\\=])\.env(?=$|[\s"';|&)<>])""")
# Forms that show names or counts, never values; the `.env` path as an argument to a
# Python script is allowed, and that script must not print it.
_ENV_SAFE = re.compile(
    r"cut\s+-d\s*=\s*-f\s*1\s+\S*\.env\b"
    r"|grep\s+-o\s+['\"]\^\[A-Z_\]\*=?['\"]\s+\S*\.env\b"
    r"|grep\s+-c\s+\.\s+\S*\.env\b"
    r"|git\s+check-ignore\b[^;&|]*"
    r"|(?:uv\s+run\s+(?:--\S+\s+)*)?python\s+\S+\.py\b[^;&|]*"
)
_PASSWORD = re.compile(r"\$(?:\{|env:)?POSTGRES_PASSWORD\b", re.IGNORECASE)
_HEREDOC = re.compile(
    r"\bpython3?(?:\s+-[^\s<]*)*\s+-?\s*<<"  # python - <<'EOF'
    r"|\bcat\s*>{1,2}\s*\S+\s*<<"  # cat > file <<'EOF'
    r"|\btee\s+(?:-a\s+)?\S+\s*<<"
    r"|\|\s*(?:uv\s+run\s+)?python3?\s+-(?:\s|$)"  # a here-string piped to python -
)
_CHECKS = (
    ["uv", "run", "ruff", "check", "--quiet"],
    ["uv", "run", "ruff", "format", "--check", "--quiet"],
    ["uv", "run", "lint-imports"],
)


def reason(command: str) -> str | None:
    """Why the command is refused, or None when it may run. Does not run the PR checks."""
    if _MERGE.search(command) and not ("--squash" in command and "--match-head-commit" in command):
        return (
            "Merge with `gh pr merge N --squash --match-head-commit <sha>`, after checking that"
            " the PR's head is the commit whose checks passed."
        )
    if _PASSWORD.search(command):
        return "Never expand POSTGRES_PASSWORD in a command; read it inside a script instead."
    if _ENV_FILE.search(_ENV_SAFE.sub(" ", command)):
        return (
            "This command could print `.env`, which holds the database password. To see the"
            " names only, use `cut -d= -f1 .env`; to use the values, pass the path to a"
            " Python script that never prints them."
        )
    if _HEREDOC.search(command):
        return (
            "Write the script or file with the Write tool, then run it with"
            " `uv run python <file>`; no heredocs."
        )
    return None


def failing_checks(cwd: Path) -> list[str]:
    failed = []
    for check in _CHECKS:
        result = subprocess.run(  # noqa: S603 - fixed commands
            check, cwd=cwd, capture_output=True, text=True, check=False
        )
        if result.returncode:
            failed.append(f"`{' '.join(check[2:])}`:\n{(result.stdout + result.stderr)[-800:]}")
    return failed


def _deny(why: str) -> None:
    decision = {"hookEventName": "PreToolUse", "permissionDecision": "deny"}
    print(json.dumps({"hookSpecificOutput": {**decision, "permissionDecisionReason": why}}))


def main() -> None:
    payload = json.load(sys.stdin)
    command = str((payload.get("tool_input") or {}).get("command", ""))
    if why := reason(command):
        _deny(why)
    elif _CREATE.search(command) and (failed := failing_checks(Path(payload.get("cwd", ".")))):
        _deny("Fix these before opening the PR:\n" + "\n".join(failed))


if __name__ == "__main__":
    main()
