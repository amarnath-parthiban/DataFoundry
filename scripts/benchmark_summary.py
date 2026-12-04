"""The full benchmark run's job summary (issue 68): each database's result for both modules.

    uv run python scripts/benchmark_summary.py evaluation >> "$GITHUB_STEP_SUMMARY"

Reads `evaluation.json` (`datafoundry eval`) and `mirage/mirage_evaluation.json`
(`datafoundry dataset eval`) in the given directory and prints Markdown. A report a crashed step
did not write is named as missing.
"""

import json
import sys
from pathlib import Path
from typing import Any


def schema_archaeologist(path: Path) -> str:
    if not path.exists():
        return "## Schema Archaeologist\n\n`datafoundry eval` wrote no report.\n"
    report: dict[str, Any] = json.loads(path.read_text("utf-8"))
    lines = [
        "## Schema Archaeologist",
        "",
        f"Pass bar {'met' if report['passed'] else 'missed'}, pooled over the"
        f" leave-one-database-out folds (algorithm {report['algorithm_version']}).",
        "",
        "| Bar | Actual | Threshold | Result |",
        "|---|---|---|---|",
    ]
    for bar in report["pass_bar"]:
        bound = "at most" if bar["at_most"] else "at least"
        lines.append(
            f"| {bar['name']} | {bar['actual']:.3f} | {bound} {bar['threshold']:.3f}"
            f" | {'pass' if bar['passed'] else 'miss'} |"
        )
    lines += [
        "",
        "| Database | Key precision | Key recall | Relationship precision"
        " | Relationship recall | Relationship F1 | Seconds |",
        "|---|---|---|---|---|---|---|",
    ]
    for database in report["databases"]:
        keys, relationships = database["keys"], database["relationships"]
        lines.append(
            f"| {database['database']} | {keys['precision']:.3f} | {keys['recall']:.3f}"
            f" | {relationships['precision']:.3f} | {relationships['recall']:.3f}"
            f" | {relationships['f1']:.3f} | {database['latency_ms'] / 1000:.1f} |"
        )
    return "\n".join(lines) + "\n"


def data_mirage(path: Path) -> str:
    if not path.exists():
        return "## Data Mirage\n\n`datafoundry dataset eval` wrote no report.\n"
    report: dict[str, Any] = json.loads(path.read_text("utf-8"))
    lines = [
        "## Data Mirage",
        "",
        f"Pass bar version {report['pass_bar']['version']}. A database passes only when every"
        " seed passes.",
        "",
        "| Database | Result | Missed | Mean seconds |",
        "|---|---|---|---|",
    ]
    for database in report["databases"]:
        missed: dict[str, list[str]] = {}
        for run in database["seeds"]:
            for bar in run["missed"]:
                missed.setdefault(bar, []).append(str(run["seed"]))
        where = "; ".join(f"{bar} (seeds {', '.join(s)})" for bar, s in sorted(missed.items()))
        seconds = database["summary"].get("seconds")
        lines.append(
            f"| {database['database']} | {'pass' if database['passed'] else 'miss'}"
            f" | {where or 'none'} | {f'{seconds["mean"]:.1f}' if seconds else 'n/a'} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    directory = Path(sys.argv[1])
    print(schema_archaeologist(directory / "evaluation.json"))
    print(data_mirage(directory / "mirage" / "mirage_evaluation.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
