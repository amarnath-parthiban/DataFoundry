"""ContractBreaker's worked example (ticket 309).

The shipped sample service with one defect switched on: POST /books answers 500 to a title
longer than 40 characters. Its OpenAPI document says nothing of a 500.

1. Run the clean sample service: the control, where any Violation is a false positive.
2. Run it again with `book_title_server_error` on. Schemathesis finds the failure;
   ContractBreaker keeps one Violation per check and operation, with the shortest
   reproduction found, and replays each three times against the same service.
3. Write the run's report.

    uv run python scripts/demo_contractbreaker.py <out> [--seed N]

Needs no app database and no LLM: both runs are stored in memory. Writes into <out> (refused if
it exists):

    report/contract_run.json, contract_run.html   the defective run's report

Prints each Violation with its reproduction. Exits 1 when the clean run has a Violation, or the
defective run has no 500 on POST /books that reproduces on every replay.
"""

import argparse
import sys
from pathlib import Path

from contract_breaker import api
from datafoundry_cli.code_commit import code_commit

DEFECT = "book_title_server_error"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    out: Path = args.out
    if out.exists():
        print(f"{out} already exists; the demo never overwrites.", file=sys.stderr)
        return 2

    runs = api.in_memory()
    clean = api.run(runs, "sample", trace_id="demo", seed=args.seed)
    print(f"Clean service: {clean.requests} requests, {len(clean.violations)} Violations.")
    defective = api.run(
        runs,
        "sample",
        trace_id="demo",
        code_commit=code_commit(),
        seed=args.seed,
        defects=[DEFECT],
    )
    print(f"With {DEFECT} on ({api.DEFECTS[DEFECT]}):")
    print(f"  {defective.requests} requests, {len(defective.violations)} Violations.\n")
    for violation in defective.violations:
        replays = (
            "not replayable"
            if violation.replays_failed is None
            else f"reproduced {violation.replays_failed}/{api.REPLAYS}"
        )
        print(
            f"{violation.method} {violation.path}  {violation.check}"
            f"  [{violation.response.status_code}]  {replays}"
        )
        print("  " + violation.message.replace("\n", "\n  "))
        for request in violation.reproduction:
            body = (request.body or b"").decode("utf-8", "replace")
            print(f"  {request.method} {request.url}  {body[:120]}")
        print()
    # The report, then Schemathesis's junit report and pytest regression test (ticket 303).
    for path in api.write_run_report(api.build_report(runs, defective.id), out / "report"):
        print(path)

    found = [
        v
        for v in defective.violations
        if (v.method, v.path, v.response.status_code) == ("POST", "/books", 500)
        and v.replays_failed == api.REPLAYS
    ]
    if clean.violations or not found:
        print(
            "\nThe example does not hold: "
            + ("the clean service has Violations. " if clean.violations else "")
            + ("no 500 on POST /books reproduced on every replay." if not found else ""),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
