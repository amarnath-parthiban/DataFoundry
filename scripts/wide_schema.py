"""`analyze` on a made-up source with many tables (ticket 522): each phase's time, the peak working
set, the number of candidates, and the size of the results and the report.

    uv run python scripts/wide_schema.py <new output file> --tables 300
        [--row-scale 1.0] [--filled] [--memory-limit-mb 10000] [--minutes 30]

The source is a SQLite file built from a fixed seed in a temporary folder: no download, no declared
Keys, and integer IDs that all start at 1, as most databases have. It shows time and memory only.
The schema is invented, so it says nothing about accuracy.

`--filled` leaves no plain column empty. Many more sets of columns are then unique by accident,
which makes more composite Keys and more candidates than the public benchmarks have.

A run past the memory or time limit is stopped, and its finished phases are still written. Run it
locally, never in CI.
"""

import argparse
import json
import logging
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Any

from mirage_latency import peak_memory_mb

from datafoundry_cli.code_commit import code_commit
from schema_archaeologist import api
from schema_archaeologist.infrastructure.report import write_html_report

SEED = 522
AREAS = ("sales", "stock", "ledger", "staff", "assets", "service", "buying", "plant")
# Kind, share of the tables, and the fewest and most rows at --row-scale 1.
KINDS = (
    ("lookup", 0.25, 5, 60),
    ("entity", 0.40, 200, 5_000),
    ("fact", 0.25, 2_000, 20_000),
    ("junction", 0.10, 500, 5_000),
)
PLAIN = ("status", "qty", "amount", "created", "note", "active", "sort_no", "ref_code", "version")
# Without --filled, these have a few empty values, so no Key can hold them.
SOMETIMES_EMPTY = {"qty", "amount", "created", "note", "ref_code"}


@dataclass(frozen=True)
class Table:
    name: str
    kind: str
    rows: int
    parents: tuple["Table", ...]
    plain: tuple[str, ...]

    def columns(self) -> list[tuple[str, str]]:
        types = {"amount": "DECIMAL(12,2)", "created": "DATE", "note": "TEXT", "ref_code": "TEXT"}
        own = [] if self.kind == "junction" else [("id", "INTEGER"), ("name", "TEXT")]
        links = [(f"{parent.name}_id", "INTEGER") for parent in self.parents]
        return [*own, *links, *((name, types.get(name, "INTEGER")) for name in self.plain)]


def plan(tables: int, row_scale: float) -> list[Table]:
    """The tables, parents first. A parent is mostly of the same area, sometimes a shared one."""
    rng = random.Random(SEED)  # noqa: S311 - reproducible, not a secret
    made: list[Table] = []
    for kind, share, fewest, most in KINDS:
        for number in range(round(tables * share)):
            area = AREAS[number % len(AREAS)]
            targets = [t for t in made if t.kind in ("lookup", "entity")]
            near = [t for t in targets if t.name.startswith(area)]
            wanted = {"lookup": 0, "entity": 2, "fact": 4, "junction": 2}[kind]
            parents: dict[str, Table] = {}
            while len(parents) < min(wanted, len(targets)):
                parent = rng.choice(near if rng.random() < 0.8 and len(near) > wanted else targets)
                parents[parent.name] = parent
            scale = 1.0 if kind == "lookup" else row_scale
            made.append(
                Table(
                    name=f"{area}_{kind}_{number}",
                    kind=kind,
                    rows=max(2, round(rng.randint(fewest, most) * scale)),
                    parents=tuple(parents.values()),
                    plain=tuple(rng.sample(PLAIN, {"lookup": 2, "junction": 1}.get(kind, 7))),
                )
            )
    return made


def _value(name: str, number: int, rng: random.Random, filled: bool) -> object:
    if not filled and name in SOMETIMES_EMPTY and rng.random() < 0.05:
        return None
    match name:
        case "amount":
            return round(rng.uniform(1, 5_000), 2)
        case "created":
            return (date(2020, 1, 1) + timedelta(days=rng.randrange(2_000))).isoformat()
        case "note":
            return f"note {rng.randrange(10_000)}"
        case "ref_code":
            return f"R{rng.randrange(100_000):05}"
        case "sort_no":
            return number % 100
        case "qty":
            return rng.randint(1, 200)
        case _:
            return rng.randrange(4)


def _rows(table: Table, rng: random.Random, filled: bool) -> Iterator[tuple[object, ...]]:
    for number in range(1, table.rows + 1):
        own = () if table.kind == "junction" else (number, f"{table.name} {number}")
        # A few parents have most of the children, as customers and products do.
        links = [1 + int(parent.rows * rng.random() ** 3) for parent in table.parents]
        yield (*own, *links, *(_value(name, number, rng, filled) for name in table.plain))


def build(path: Path, tables: list[Table], filled: bool) -> None:
    rng = random.Random(SEED)  # noqa: S311 - reproducible, not a secret
    connection = sqlite3.connect(path)
    try:
        for table in tables:
            columns = table.columns()
            definition = ", ".join(f'"{name}" {kind}' for name, kind in columns)
            connection.execute(f'CREATE TABLE "{table.name}" ({definition})')
            marks = ", ".join("?" * len(columns))
            connection.executemany(
                f'INSERT INTO "{table.name}" VALUES ({marks})',  # noqa: S608 - names made above
                _rows(table, rng, filled),
            )
        connection.commit()
    finally:
        connection.close()


class _Finished(logging.Handler):
    """Keeps each finished phase, so a run that is stopped still reports them."""

    def __init__(self) -> None:
        super().__init__()
        self.phases: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if phase := getattr(record, "phase", None):
            kept = {key: getattr(record, key) for key in ("duration_ms", "count_in", "count_out")}
            self.phases.append({"name": phase, **kept})


def measure(folder: Path, args: argparse.Namespace, document: dict[str, Any]) -> None:
    """Fills `document` as the run goes on, and writes it to `args.out` at the end."""
    path = folder / "wide.db"
    planned = plan(args.tables, args.row_scale)
    build(path, planned, args.filled)
    state = api.in_memory()
    source = api.add_source(state, name="wide", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(state, source, None)
    finished = _Finished()
    logging.getLogger().addHandler(finished)
    started = time.perf_counter()

    def write(status: str, **more: object) -> None:
        document.update(
            status=status,
            analyze_seconds=round(time.perf_counter() - started, 1),
            peak_mb=round(peak_memory_mb()),
            phases=finished.phases,
            **more,
        )
        text = json.dumps(document, indent=2) + "\n"
        args.out.write_text(text, encoding="utf-8", newline="\n")

    def watch() -> None:
        while True:
            time.sleep(1)
            if peak_memory_mb() > args.memory_limit_mb:
                reason = "stopped: memory limit"
            elif time.perf_counter() - started > args.minutes * 60:
                reason = "stopped: time limit"
            else:
                continue
            write(reason)
            os._exit(3)

    document.update(
        tables=len(planned),
        columns=sum(len(t.columns()) for t in planned),
        rows=sum(t.rows for t in planned),
        links_built=sum(len(t.parents) for t in planned),
        source_mb=round(path.stat().st_size / 1e6, 1),
        peak_mb_before=round(peak_memory_mb()),
    )
    threading.Thread(target=watch, daemon=True).start()
    run = api.analyze(state, source, None, trace_id="wide-schema")
    write(run.status)
    claims = api.get_claims(state, run.id)
    stored = [*claims, *state.runs.claims(run.id, "undecided"), *state.runs.profiles(run.id)]
    began = time.perf_counter()
    page = write_html_report(api.build_report(state, run.id), folder)
    write(
        run.status,
        claims=dict(Counter(claim.kind for claim in claims)),
        results_mb=round(sum(len(item.model_dump_json()) for item in stored) / 1e6, 2),
        report_mb=round(page.stat().st_size / 1e6, 2),
        report_seconds=round(time.perf_counter() - began, 1),
    )
    os._exit(0)  # the watching thread must not write again


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--tables", type=int, default=300)
    parser.add_argument("--row-scale", type=float, default=1.0)
    parser.add_argument("--filled", action="store_true")
    parser.add_argument("--memory-limit-mb", type=int, default=10_000)
    parser.add_argument("--minutes", type=float, default=30)
    parser.add_argument("--folder", type=Path, help=argparse.SUPPRESS)  # set for the child process
    args = parser.parse_args()
    if args.folder:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
        document = {
            "schema_version": 1,
            "generated_at": datetime.now(UTC).isoformat(),
            "algorithm_version": version("datafoundry-schema-archaeologist"),
            "code_commit": code_commit(),
            "seed": SEED,
            "row_scale": args.row_scale,
            "filled": args.filled,
        }
        measure(args.folder, args, document)
        return
    if args.out.exists():
        raise SystemExit(f"{args.out} exists; name a new file.")
    # The child's temporary files, the probe's too, go with this folder even when it is stopped.
    with tempfile.TemporaryDirectory(prefix="datafoundry-wide-") as folder:
        places = dict.fromkeys(("TMPDIR", "TEMP", "TMP"), folder)
        command = [sys.executable, __file__, *sys.argv[1:], "--folder", folder]
        done = subprocess.run(command, env={**os.environ, **places}, check=False)  # noqa: S603
    raise SystemExit(done.returncode)


if __name__ == "__main__":
    main()
