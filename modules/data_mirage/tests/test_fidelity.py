from datetime import UTC, date, datetime, timedelta, timezone

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from data_mirage.domain.fidelity import measure
from data_mirage.domain.generation import Generated, generate
from data_mirage.domain.model import (
    Blueprint,
    Column,
    Family,
    GeneratedTable,
    GenerationConfig,
    Key,
    Method,
    Relationship,
    SourceTable,
    Table,
    TableSummary,
)


def _copy(columns: dict[str, list[object]], methods: dict[str, Method]) -> Generated:
    rows = len(next(iter(columns.values())))
    return Generated(
        tables=(GeneratedTable("s.t", columns),),
        summaries=(TableSummary(name="s.t", rows=rows, columns=methods),),
        keys=(),
        relationships=(),
        fitted={"s.t": tuple(range(rows))},
    )


def test_known_distances() -> None:
    source = {
        "s.t": SourceTable(
            4,
            {
                "x": [1, 2, 3, None],
                "y": [1, 2, 3, 4],
                "c": ["a", "a", "b", "b"],
                "d": ["p", "q", "p", "q"],
            },
        )
    }
    copy = _copy(
        {
            "x": [3, 4, 5, 6],
            "y": [4, 3, 2, 1],
            "c": ["a", "a", "a", "b"],
            "d": ["p", "q", "p", "q"],
            "k": [1, 2, 3, 4],
        },
        {"x": "marginal", "y": "marginal", "c": "categorical", "d": "categorical", "k": "key"},
    )
    fidelity = measure("gaussian_copula", source, copy)
    columns = {c.column: c for c in fidelity.columns}
    assert set(columns) == {"x", "y", "c", "d"}  # keys are not measured
    assert columns["x"].metric == "ks_complement"
    assert columns["x"].score == pytest.approx(
        0.25
    )  # ECDFs of {1, 2, 3} and {3, 4, 5, 6} differ most at 3
    assert columns["x"].null_score == pytest.approx(0.75)
    assert columns["c"].metric == "tv_complement"
    assert columns["c"].score == pytest.approx(0.75)
    pairs = {p.columns: p for p in fidelity.pairs}
    assert pairs[("x", "y")].metric == "correlation_similarity"
    assert pairs[("x", "y")].score == pytest.approx(0)  # Spearman +1 in the source, -1 here
    assert pairs[("c", "d")].metric == "contingency_similarity"
    assert pairs[("c", "d")].score == pytest.approx(0.75)


def test_known_seasonality_and_date_order() -> None:
    # Mondays, three in January and one in February, each followed by a Tuesday (issue 62).
    mondays = [date(2024, 1, 1), date(2024, 1, 8), date(2024, 1, 15), date(2024, 2, 5)]
    late = datetime(2024, 1, 2, 2, tzinfo=timezone(timedelta(hours=5)))  # Monday 21:00 UTC
    source = {
        "s.t": SourceTable(
            4,
            {"d": mondays, "e": [d + timedelta(days=1) for d in mondays], "t": [late] * 4},
        )
    }
    tuesdays: list[object] = [date(2024, 1, 2 + 7 * i) for i in range(4)]
    copy = _copy(
        {
            "d": tuesdays,
            "e": [date(2024, 1, 1), *(date(2024, 1, 10 + 7 * i) for i in range(3))],
            "t": [datetime(2024, 1, 1, 21, tzinfo=UTC)] * 4,
        },
        {"d": "marginal", "e": "marginal", "t": "marginal"},
    )
    fidelity = measure("gaussian_copula", source, copy)
    assert fidelity.seasonality is not None
    seasons = {s.column: (s.weekday_score, s.month_score) for s in fidelity.seasonality}
    assert seasons["d"] == pytest.approx((0, 0.75))  # Tuesdays for Mondays; all in January
    assert seasons["t"] == (1, 1)  # days are UTC days
    assert fidelity.date_orders is not None
    assert [(o.columns, o.violation_rate) for o in fidelity.date_orders] == [(("d", "e"), 0.25)]


def test_cross_pairs_join_each_child_row_to_its_parent() -> None:
    parent: dict[str, list[object]] = {
        "id": [1, 2, 3, 4],
        "x": [1, 2, 3, 4],
        "c": ["a", "a", "b", "b"],
    }
    source = {
        "s.p": SourceTable(4, parent),
        "s.k": SourceTable(
            5, {"pid": [1, 2, 3, 4, None], "y": [1, 2, 3, 4, 9], "d": ["a", "a", "b", "b", "a"]}
        ),
    }
    child: dict[str, list[object]] = {
        "pid": [4, 3, 2, 1, None],
        "y": [1, 2, 3, 4, 9],
        "d": ["a", "a", "b", "b", "a"],
    }
    link = Relationship(child="s.k", child_columns=("pid",), parent="s.p", parent_columns=("id",))
    copy = Generated(
        tables=(GeneratedTable("s.p", parent), GeneratedTable("s.k", child)),
        summaries=(
            TableSummary(
                name="s.p", rows=4, columns={"id": "key", "x": "marginal", "c": "categorical"}
            ),
            TableSummary(
                name="s.k",
                rows=5,
                columns={"pid": "foreign_key", "y": "marginal", "d": "categorical"},
            ),
        ),
        keys=(),
        relationships=(link,),
        fitted={"s.p": (0, 1, 2, 3), "s.k": (0, 1, 2, 3, 4)},
    )
    cross = {p.columns: p for p in measure("gaussian_copula", source, copy).cross_pairs}
    assert set(cross) == {("x", "y"), ("c", "d")}  # numbers with numbers, labels with labels
    assert cross[("x", "y")].relationship == link.describe()
    assert cross[("x", "y")].score == pytest.approx(0)  # Spearman +1 in the source, -1 here
    assert cross[("c", "d")].score == pytest.approx(0)  # no joined label pair in common
    itself = {"s.p": SourceTable(4, parent), "s.k": SourceTable(5, child)}
    assert all(p.score == 1 for p in measure("gaussian_copula", itself, copy).cross_pairs)


def _table(name: str, *columns: tuple[str, Family]) -> Table:
    return Table(
        name=name,
        columns=tuple(Column(name=n, data_type=f, family=f, nullable=False) for n, f in columns),
    )


def test_copula_keeps_a_correlation_the_baseline_loses() -> None:
    rng = np.random.default_rng(0)
    x = rng.normal(size=500)
    y = x + rng.normal(scale=0.2, size=500)
    blueprint = Blueprint(tables=(_table("s.t", ("x", "float"), ("y", "float"), ("band", "text")),))
    source = {
        "s.t": SourceTable(
            500, {"x": x.tolist(), "y": y.tolist(), "band": ["low" if v < 0 else "high" for v in x]}
        )
    }

    def fidelity(generator: str) -> dict[str, float]:
        config = GenerationConfig.model_validate({"generator": generator})
        generated = generate(blueprint, source, config)
        values = generated.tables[0].columns
        x = np.asarray(values["x"], dtype=float)
        agree = float(np.mean((np.asarray(values["band"]) == "low") == (x < 0)))
        pairs = measure(config.generator, source, generated).pairs
        return {"pair": next(p.score for p in pairs if p.columns == ("x", "y")), "agree": agree}

    copula, baseline = fidelity("gaussian_copula"), fidelity("independent_marginals")
    assert copula["pair"] > 0.97 > 0.6 > baseline["pair"]
    # A two-label column's tied normal scores weaken its correlation, so the copula keeps the
    # label's link to x only partly (about 0.8 here); independence gives about 0.5.
    assert copula["agree"] > 0.75 > 0.6 > baseline["agree"]


@pytest.mark.parametrize("family", ["integer", "text"])
def test_a_relationship_keeps_children_per_parent_across_key_types(family: Family) -> None:
    counts = [5, 0, 0, 3, 1, 0, 7, 0]  # uneven, so children given to random parents score < 1
    owners = [p for p, k in enumerate(counts, start=1) for _ in range(k)]
    blueprint = Blueprint(
        tables=(
            _table("s.parent", ("id", "integer")),
            _table("s.child", ("id", "integer"), ("parent_id", family)),
        ),
        keys=(Key(table="s.parent", columns=("id",), primary=True),),
        relationships=(
            Relationship(
                child="s.child",
                child_columns=("parent_id",),
                parent="s.parent",
                parent_columns=("id",),
            ),
        ),
    )
    source = {
        "s.parent": SourceTable(len(counts), {"id": list(range(1, len(counts) + 1))}),
        "s.child": SourceTable(
            len(owners),
            {
                "id": list(range(len(owners))),
                "parent_id": [o if family == "integer" else str(o) for o in owners],
            },
        ),
    }
    generated = generate(blueprint, source, GenerationConfig())
    [relationship] = measure("gaussian_copula", source, generated).relationships
    assert relationship.score == 1


_numbers = st.lists(st.one_of(st.none(), st.integers(-50, 50)), min_size=1, max_size=30)
_labels = st.lists(st.one_of(st.none(), st.sampled_from("abc")), min_size=1, max_size=30)


@settings(max_examples=60, deadline=None)
@given(data=st.data())
def test_every_score_is_in_the_unit_interval_and_one_for_a_copy(data: st.DataObject) -> None:
    rows = data.draw(st.integers(1, 30))
    columns: dict[str, list[object]] = {
        "x": _repeat(data.draw(_numbers), rows),
        "y": _repeat(data.draw(_numbers), rows),
        "c": _repeat(data.draw(_labels), rows),
        "d": _repeat(data.draw(_labels), rows),
    }
    fake = {name: list(data.draw(st.permutations(v))) for name, v in columns.items()}
    methods: dict[str, Method] = {
        "x": "marginal",
        "y": "marginal",
        "c": "categorical",
        "d": "categorical",
    }
    source = {"s.t": SourceTable(rows, columns)}
    measured = measure("gaussian_copula", source, _copy(fake, methods))
    scores = [m.score for m in measured.columns] + [m.score for m in measured.pairs]
    scores += [m.null_score for m in measured.columns]
    assert all(0 <= s <= 1 for s in scores)
    itself = measure("gaussian_copula", source, _copy(columns, methods))
    assert all(m.score == 1 for m in itself.columns)
    assert all(m.score == 1 for m in itself.pairs)


def _repeat(values: list[int | None] | list[str | None], rows: int) -> list[object]:
    return [values[i % len(values)] for i in range(rows)]
