from collections.abc import Mapping, Sequence
from datetime import date, timedelta

import pytest

from data_mirage.domain.charts import chart
from data_mirage.domain.generation import Generated
from data_mirage.domain.model import (
    Charts,
    GeneratedTable,
    GenerationConfig,
    Method,
    SourceTable,
    TableSummary,
)

_CONFIG = GenerationConfig()  # k = 5


def _charts(
    source: Mapping[str, Sequence[object]],
    fake: Mapping[str, Sequence[object]],
    methods: dict[str, Method],
) -> Charts:
    rows = len(next(iter(fake.values())))
    generated = Generated(
        tables=(GeneratedTable("s.t", {k: list(v) for k, v in fake.items()}),),
        summaries=(TableSummary(name="s.t", rows=rows, columns=methods),),
        keys=(),
        relationships=(),
        fitted={"s.t": tuple(range(rows))},
    )
    return chart({"s.t": SourceTable(len(next(iter(source.values()))), source)}, generated, _CONFIG)


def test_histogram_edges_hide_the_extremes_and_shares_add_up() -> None:
    salary = [1_000 + 10 * i for i in range(100)] + [987_654.0]  # one outlier
    charts = _charts(
        {"salary": salary}, {"salary": [1_000.0, 1_500.0, 2_000.0, None]}, {"salary": "marginal"}
    )
    (histogram,) = charts.histograms
    edges = [float(e) for e in histogram.edges]
    assert edges[0] <= 1_040  # around the 5th smallest value
    assert edges[-1] >= 1_950  # and the 5th largest
    assert edges[-1] < 10_000  # the outlier is in the last bin, not on an edge
    assert len(histogram.source) == len(histogram.synthetic) == len(edges) - 1
    assert sum(histogram.source) == pytest.approx(1, abs=1e-5)
    assert sum(histogram.synthetic) == pytest.approx(1, abs=1e-5)  # nulls are left out


def test_dates_get_date_edges() -> None:
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(60)]
    charts = _charts({"day": days}, {"day": days[::-1]}, {"day": "marginal"})
    (histogram,) = charts.histograms
    assert all(len(e) == 10 and e[4] == "-" for e in histogram.edges)


def test_rare_labels_count_as_other() -> None:
    tier = ["gold"] * 10 + ["silver"] * 6 + ["secret"] * 2
    charts = _charts(
        {"tier": tier}, {"tier": ["gold", "silver", "bronze", None]}, {"tier": "categorical"}
    )
    (shares,) = charts.categories
    assert shares.labels == ("gold", "silver")  # "secret" is in fewer than 5 source rows
    assert shares.other_source == pytest.approx(2 / 18, abs=1e-6)
    assert shares.synthetic == pytest.approx((1 / 3, 1 / 3), abs=1e-6)
    assert shares.other_synthetic == pytest.approx(1 / 3, abs=1e-6)


def test_correlations_compare_source_and_copy() -> None:
    x = list(range(20))
    charts = _charts(
        {"x": x, "y": [2 * v for v in x], "key": x},
        {"x": x, "y": [-v for v in x], "key": x},
        {"x": "marginal", "y": "marginal", "key": "key"},
    )
    (matrix,) = charts.correlations
    assert matrix.columns == ("x", "y")  # keys are not modelled
    assert matrix.source[0][1] == pytest.approx(1)
    assert matrix.synthetic[0][1] == pytest.approx(-1)
