"""PostToolUse hook: format and lint-fix a Python file right after Claude edits it."""

import json
import subprocess
import sys

path = json.load(sys.stdin).get("tool_input", {}).get("file_path", "")
if path.endswith(".py"):
    subprocess.run(["ruff", "format", "--quiet", path], check=False)  # noqa: S603, S607
    # F401 stays unfixed: an import added one edit before its first use must survive.
    fix = ["ruff", "check", "--fix", "--unfixable", "F401", "--quiet", path]
    subprocess.run(fix, check=False)  # noqa: S603
