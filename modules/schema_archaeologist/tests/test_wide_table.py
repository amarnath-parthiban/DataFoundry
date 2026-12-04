"""What the composite Key check cap costs on a wide table (issue #41)."""

import logging
import sqlite3
from pathlib import Path

import pytest

from schema_archaeologist import api
from schema_archaeologist.application.analysis import Phases, infer
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe

COLUMNS = [f"c{n:03}" for n in range(150)]
PLANTED = ("c005", "c149")  # the 879th of 11,175 column pairs, in column order


@pytest.mark.benchmark
def test_wide_table_cap_sweep(tmp_path: Path) -> None:
    """150 integer columns and 100 rows. Every column has 10 values, so every pair passes the
    distinct-count filter and costs a Key check, but only the planted pair is unique.
    Run with `-rP` to see the time each cap takes."""
    path = tmp_path / "wide.db"
    rows = []
    for i in range(100):
        row = [(i % 20) // 2] * len(COLUMNS)  # no filler pair is unique, even with c005 or c149
        row[COLUMNS.index(PLANTED[0])] = i // 10
        row[COLUMNS.index(PLANTED[1])] = i % 10
        rows.append(row)
    with sqlite3.connect(path) as connection:
        connection.execute(f"CREATE TABLE wide ({', '.join(f'{c} INTEGER' for c in COLUMNS)})")
        insert = f"INSERT INTO wide VALUES ({', '.join('?' * len(COLUMNS))})"  # noqa: S608 - placeholders
        connection.executemany(insert, rows)
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="wide", url=f"sqlite:///{path.as_posix()}")
    structure = api.take_snapshot(adapters, source, None).snapshot.structure

    found = {}
    for cap in (50, 200, 1000, 11175):
        config = api.RunConfig(
            model=adapters.model,
            model_sha256=adapters.model_sha256,
            max_key_width=2,
            max_composite_key_checks=cap,
        )
        phases = Phases(logging.LoggerAdapter(logging.getLogger(__name__), {}))
        with DuckDbDataProbe().open(source, None) as probe:
            inference = infer(probe, structure, config, phases)
        found[cap] = ("main.wide", PLANTED) in {(k.asset, k.columns) for k in inference.keys}
        (generate,) = (t for t in phases.timings if t.name == "generate candidates")
        print(f"cap {cap:>5}: planted Key found {found[cap]!s:<5} in {generate.duration_ms} ms")

    assert found == {50: False, 200: False, 1000: True, 11175: True}
