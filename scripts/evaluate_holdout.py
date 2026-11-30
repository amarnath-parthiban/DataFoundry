"""Evaluate the sealed holdout once, at a release, with the shipped model (ticket 008).

    uv run python scripts/evaluate_holdout.py docs/releases/<version>/holdout.json

Refuses to overwrite: the holdout is scored once per release, and its number is published as
it is. Prints the headline numbers and the report's path.
"""

import sys
import uuid
from pathlib import Path

from schema_archaeologist import api


def main() -> int:
    out = Path(sys.argv[1])
    if out.exists():
        print(f"{out} exists: the holdout is evaluated once per release.")
        return 1
    model, sha256 = api.load_model()
    benchmark = api.load_benchmark("ctu_financial", holdout=True)
    report = api.evaluate_holdout(benchmark, model, sha256, trace_id=uuid.uuid4().hex)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="")
    keys, links = report.result.keys, report.result.relationships
    print(
        f"Key precision {keys.precision:.3f}, recall {keys.recall:.3f}; Relationship precision "
        f"{links.precision:.3f}, recall {links.recall:.3f}, F1 {links.f1:.3f}; "
        f"ECE {report.calibration.ece:.3f}"
    )
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
