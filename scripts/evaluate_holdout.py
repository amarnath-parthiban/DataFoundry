"""Evaluate a holdout once, by name, at a release, with the shipped model (tickets 008 and 015).

    uv run python scripts/evaluate_holdout.py musicbrainz reports/v<version>/holdout.json
    uv run python scripts/evaluate_holdout.py ctu_financial reports/v<version>/ctu_financial.json

The sealed holdout, `SEALED_HOLDOUT`, is scored once per release, and its number is published as
it is. A retired holdout is an unsealed reference: scored the same way, but never reported as a
holdout result. This is the only code that evaluates a holdout.

Refuses to overwrite. Prints the headline numbers and the report's path.
"""

import sys
import uuid
from collections import Counter
from pathlib import Path

from datafoundry_cli.code_commit import code_commit
from schema_archaeologist import api


def main() -> int:
    names = (api.SEALED_HOLDOUT, *api.RETIRED_HOLDOUTS)
    if len(sys.argv) != 3 or sys.argv[1] not in names:
        print(f"Usage: evaluate_holdout.py {{{'|'.join(names)}}} <report.json>")
        return 2
    name, out = sys.argv[1], Path(sys.argv[2])
    if out.exists():
        print(f"{out} exists: a holdout is evaluated once per release.")
        return 1
    model, sha256 = api.load_model()
    benchmark = api.load_benchmark(name, holdout=True)
    report = api.evaluate_holdout(
        benchmark, model, sha256, trace_id=uuid.uuid4().hex, code_commit=code_commit()
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="")
    keys, links = report.result.keys, report.result.relationships
    print("Sealed holdout" if name == api.SEALED_HOLDOUT else "Retired holdout, a reference")
    print(
        f"Key precision {keys.precision:.3f}, recall {keys.recall:.3f}; Relationship precision "
        f"{links.precision:.3f}, recall {links.recall:.3f}, F1 {links.f1:.3f}; "
        f"ECE {report.calibration.ece:.3f}"
    )
    classes = Counter(miss.failure_class for miss in report.result.misses)
    print("Misses by failure class:", ", ".join(f"{c} {n}" for c, n in classes.items()) or "none")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
