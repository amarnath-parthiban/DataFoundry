"""Which Git commit this copy of DataFoundry runs from (roadmap item S0.2, decision MD-02)."""

import shutil
import subprocess
from pathlib import Path

# What can change a result: the code, the package data beside it and the locked dependencies.
_CODE = (":/apps", ":/modules", ":/packages", ":/scripts", ":/uv.lock")


def code_commit(file: Path = Path(__file__)) -> str | None:
    """The full hash of the commit that `file`, a source file, runs from, with "-dirty" after it
    when code in its checkout has changes that are not committed, new files included. None
    without Git, or when `file` is an installed copy that no checkout tracks."""
    git = shutil.which("git")
    # On Windows `which` looks in the current directory first, and returns that as a relative
    # path: a git.exe left in a data folder must not run.
    if git is None or not Path(git).is_absolute():
        return None

    def ask(*arguments: str) -> list[str]:
        done = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [git, "-C", str(file.parent), "--no-optional-locks", *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=30,
        )
        return done.stdout.splitlines()

    try:
        # The second name fails unless HEAD holds `file`.
        commit = ask("rev-parse", "HEAD", f"HEAD:./{file.name}")[0]
        changed = ask("status", "--porcelain", "--", *_CODE)
    except (OSError, subprocess.SubprocessError):
        return None
    return f"{commit}-dirty" if changed else commit
