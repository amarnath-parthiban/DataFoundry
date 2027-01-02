"""PROTOTYPE, throwaway (ticket 517). Builds the made-up database in schema.txt, runs the real
`analyze` on it, and keeps the report as sample.json, which build_document.py reads.

    uv run --no-sync python prototype-517/analyze_sample.py
"""

import random
import sqlite3
import tempfile
from datetime import date, timedelta
from pathlib import Path

from schema_archaeologist import api

HERE = Path(__file__).parent
WORDS = ["north", "south", "alder", "birch", "cedar", "delta", "ember", "flint", "grove", "haven", "iris", "juno", "kelp", "lumen"]


def parse():
    for line in (HERE / "schema.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        head, links, plain = (part.strip() for part in line.split("|"))
        name, kind, rows, *key = head.split()
        parsed = []
        for link in links.split():
            column, parent = link.split(">")
            parsed.append((column, parent.rstrip("?!"), parent[-1] if parent[-1] in "?!" else ""))
        yield name, kind, int(rows), (key or [None])[0], parsed, plain.split()


def sql_type(column):
    if column.endswith(("_date", "_from", "_to")) and column not in ("from_bin", "to_bin"):
        return "DATE"
    if column.endswith("_amt"):
        return "DECIMAL(12,2)"
    numeric = ("_qty", "_no", "_pct", "_days", "_ref")
    if column in ("qty", "weight", "priority", "score") or column.startswith(
        ("qty_", "is_", "lead_")
    ):
        return "INTEGER"
    return "INTEGER" if column.endswith(numeric) and "sku" not in column else "TEXT"


def value(column, kind, n, rows, rng):
    t = sql_type(column)
    if column.endswith("_to") and rng.random() < 0.3:
        return None
    if t == "DATE":
        return (date(2019, 1, 1) + timedelta(days=rng.randrange(2500))).isoformat()
    if t.startswith("DECIMAL"):
        return None if rng.random() < 0.02 else round(rng.uniform(1, 4000), 2)
    if column.startswith("is_"):
        return int(rng.random() < 0.9)
    if t == "INTEGER":
        return rng.randrange(1, 60) if rng.random() > 0.03 else None
    if column.endswith("_kind"):
        return rng.choice(WORDS[:5])
    if kind == "lookup" and column == "name":
        return f"{WORDS[n % len(WORDS)]} {n}"
    if rng.random() < 0.08:
        return None
    return f"{rng.choice(WORDS)} {rng.choice(WORDS)} {rng.randrange(rows)}"


def main():
    rng = random.Random(517)
    spec = list(parse())
    rows_of = {name: rows for name, _, rows, *_ in spec}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = Path(folder) / "northgate_ops.db"
        db = sqlite3.connect(path)
        for name, kind, rows, key, links, plain in spec:
            columns = [(key, "INTEGER")] if key else []
            columns += [(c, "INTEGER") for c, _, _ in links]
            columns += [(c, sql_type(c)) for c in plain]
            db.execute(f"CREATE TABLE {name} ({', '.join(f'{c} {t}' for c, t in columns)})")
            made = []
            for n in range(1, rows + 1):
                row = [n] if key else []
                for _, parent, mark in links:
                    size = rows_of[parent]
                    target = 1 + int(size * rng.random() ** 2)
                    if mark == "?" and rng.random() < 0.4:
                        target = None
                    elif mark == "!" and rng.random() < 0.04:
                        target = size + rng.randrange(1, 400)
                    row.append(target)
                row += [value(c, kind, n, rows, rng) for c in plain]
                made.append(row)
            db.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * len(columns))})", made)
        # A view, as real databases have.
        db.execute(
            "CREATE VIEW v_open_orders AS SELECT o.*, c.name FROM sales_order o"
            " JOIN customer c ON c.customer_id = o.customer_id WHERE o.status < 5"
        )
        db.commit()
        db.close()
        state = api.in_memory()
        source = api.add_source(state, name="northgate_ops", url=f"sqlite:///{path.as_posix()}")
        snapshot = api.take_snapshot(state, source, None)
        run = api.analyze(state, source, None, trace_id="prototype-517")
        report = api.build_report(state, run.id)
        (HERE / "sample.json").write_text(report.model_dump_json(), encoding="utf-8")
        structure = state.snapshots.latest(source.id).structure
        (HERE / "structure.json").write_text(structure.model_dump_json(), encoding="utf-8")
        true = {(name, (c,), parent) for name, _, _, _, links, _ in spec for c, parent, _ in links}
        found = {
            (c.dependent_asset, c.dependent_columns, c.referenced_asset)
            for c in report.claims
            if c.kind == "relationship"
        }
        strip = lambda items: {(a.split(".")[-1], b, c.split(".")[-1]) for a, b, c in items}
        found = strip(found)
        print("run", run.status, "links built", len(true), "found", len(true & found))
        print("wrong", len(found - true), sorted(found - true)[:12])
        print("undecided", len(report.undecided))


main()
