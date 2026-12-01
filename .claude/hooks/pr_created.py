"""PostToolUse hook for Bash and PowerShell: after `gh pr create`, ask Claude to turn on
Auto-fix for the new pull request.

A hook cannot flip the app's switch itself, and the app has no default for it, so this adds
the standing instruction to Claude's context. The app may still ask for approval.
"""

import json
import re
import sys

_CREATE = re.compile(r"\bgh\s+pr\s+create\b")
_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")


def instruction(command: str, output: str) -> str | None:
    if not _CREATE.search(command) or not (url := _URL.search(output)):
        return None
    return (
        f"The user wants Auto-fix on for every pull request in this project. For {url[0]}:"
        " call mcp__ccd_pr__get_status, bind it with mcp__ccd_pr__bind_pr if it is not"
        " bound, then call mcp__ccd_pr__set_monitor with auto_fix and address_comments true"
        " and this url."
    )


def main() -> None:
    payload = json.load(sys.stdin)
    command = str((payload.get("tool_input") or {}).get("command", ""))
    if text := instruction(command, json.dumps(payload.get("tool_response"))):
        context = {"hookEventName": "PostToolUse", "additionalContext": text}
        print(json.dumps({"hookSpecificOutput": context}))


if __name__ == "__main__":
    main()
