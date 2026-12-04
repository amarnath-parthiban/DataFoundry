"""The value reader shares one object per repeated value without merging values that only
compare equal (issue 65)."""

from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from data_mirage.domain.model import Column, SourceRef, Table
from data_mirage.infrastructure import reader
from data_mirage.infrastructure.reader import DuckDbValueReader


def test_repeated_values_share_one_object_and_keep_their_form(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "values.duckdb"
    with duckdb.connect(str(path)) as connection:
        connection.execute("CREATE TABLE t (x DOUBLE, d DECIMAL(6, 2), s VARCHAR)")
        connection.execute(
            "INSERT INTO t VALUES (0.5, 1.00, 'a'), (0.0, 1.00, 'a'), (1.5, 2.50, NULL),"
            " (1.5, 1.00, 'a'), (NULL, NULL, 'b')"
        )
    monkeypatch.setattr(reader, "_CHUNK", 2)  # repeats cross the fetch chunks
    table = Table(
        name="main.t",
        columns=(
            Column(name="x", data_type="DOUBLE", family="float", nullable=True),
            Column(name="d", data_type="DECIMAL", family="decimal", nullable=True),
            Column(name="s", data_type="VARCHAR", family="text", nullable=True),
        ),
    )
    source = SourceRef(
        name="v", kind="duckdb", url=f"duckdb:///{path.as_posix()}", password_env=None
    )
    with DuckDbValueReader().open(source, None) as session:
        read = session.read(table)

    assert read.rows == 5
    x, d, s = (list(read.columns[n]) for n in ("x", "d", "s"))
    assert [str(v) for v in x] == ["0.0", "0.5", "1.5", "1.5", "None"]  # sorted, nulls last
    assert sorted(str(v) for v in d) == ["1.00", "1.00", "1.00", "2.50", "None"]
    assert all(type(v) is Decimal for v in d if v is not None)
    assert len({id(v) for v in x if v == 1.5}) == 1
    assert len({id(v) for v in d if v == Decimal("1.00")}) == 1
    assert len({id(v) for v in s if v == "a"}) == 1
