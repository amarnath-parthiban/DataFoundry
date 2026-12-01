import numpy as np
import pytest

from data_mirage.domain.generation import Generated, generate
from data_mirage.domain.model import (
    Blueprint,
    Column,
    Family,
    GeneratedTable,
    GenerationConfig,
    Method,
    SourceTable,
    Table,
    TableSummary,
)
from data_mirage.domain.privacy import audit

_CONFIG = GenerationConfig()


def _generated(
    columns: dict[str, list[object]], methods: dict[str, Method], fitted: range
) -> Generated:
    rows = len(next(iter(columns.values())))
    return Generated(
        tables=(GeneratedTable("s.t", columns),),
        summaries=(TableSummary(name="s.t", rows=rows, columns=methods),),
        keys=(),
        relationships=(),
        fitted={"s.t": tuple(fitted)},
    )


def test_exact_copies_and_rare_labels() -> None:
    source = {
        "s.t": SourceTable(
            10,
            {
                "x": list(range(10)),
                "c": ["a"] * 8 + ["z"] * 2,
                "flag": [False] * 9 + [True],
                "k": list(range(10)),
            },
        )
    }
    fake = _generated(
        {
            "x": [0, 1, 100, 100],
            "c": ["a", "a", "a", "z"],
            "flag": [False, False, False, False],
            "k": [0, 1, 2, 3],  # a key: fresh values, never compared
        },
        {"x": "marginal", "c": "categorical", "flag": "marginal", "k": "key"},
        range(8),
    )
    risk = audit(source, fake, _CONFIG)
    (table,) = risk.tables
    assert table.columns == ("x", "c", "flag")
    assert table.exact_copy_rate == pytest.approx(0.5)  # (0, a, False) and (1, a, False)
    assert table.rare_labels == {"c": 1, "flag": 0}  # "z" is in 2 source rows; True is unused
    assert table.reference_rows == 2
    kinds = {(w.kind, w.column) for w in risk.warnings}
    assert {("exact_copy", None), ("rare_label", "c")} <= kinds
    assert ("rare_label", "flag") not in kinds


def _normal(rows: int, seed: int) -> dict[str, list[object]]:
    rng = np.random.default_rng(seed)
    return {"x": rng.normal(size=rows).tolist(), "y": rng.normal(size=rows).tolist()}


_NUMBERS: dict[str, Method] = {"x": "marginal", "y": "marginal"}


def test_distance_to_closest_record_tells_memorizing_from_fresh_rows() -> None:
    real = _normal(1000, 0)
    source = {"s.t": SourceTable(1000, real)}
    fitted = range(500)  # half held out, so the memorized rows all sit in the fitted sample
    memorized = _generated({n: v[:500] for n, v in real.items()}, _NUMBERS, fitted)
    fresh = _generated(_normal(500, 1), _NUMBERS, fitted)

    copied = audit(source, memorized, _CONFIG)
    assert copied.tables[0].exact_copy_rate == 1
    assert copied.tables[0].dcr_share == 1
    assert {w.kind for w in copied.warnings} == {"exact_copy", "dcr_share"}

    new = audit(source, fresh, _CONFIG)
    assert new.tables[0].exact_copy_rate == 0
    assert new.tables[0].dcr_share == pytest.approx(0.5, abs=0.06)
    assert new.warnings == ()


def test_no_holdout_means_no_distance_share() -> None:
    real = _normal(10, 0)
    risk = audit({"s.t": SourceTable(10, real)}, _generated(real, _NUMBERS, range(10)), _CONFIG)
    assert risk.tables[0].dcr_share is None
    assert risk.tables[0].reference_rows == 0


def test_the_copula_neither_copies_nor_memorizes() -> None:
    rng = np.random.default_rng(0)
    x = rng.normal(size=1000)
    columns: tuple[tuple[str, Family], ...] = (("x", "float"), ("y", "float"), ("band", "text"))
    blueprint = Blueprint(
        tables=(
            Table(
                name="s.t",
                columns=tuple(
                    Column(name=n, data_type=f, family=f, nullable=False) for n, f in columns
                ),
            ),
        )
    )
    source = {
        "s.t": SourceTable(
            1000,
            {
                "x": x.tolist(),
                "y": (x + rng.normal(scale=0.2, size=1000)).tolist(),
                "band": ["low" if v < 0 else "high" for v in x],
            },
        )
    }
    generated = generate(blueprint, source, _CONFIG)
    risk = audit(source, generated, _CONFIG)
    (table,) = risk.tables
    assert table.columns == ("x", "y", "band")
    assert table.exact_copy_rate == 0
    assert table.dcr_share is not None
    assert table.dcr_share < 0.6
    assert risk.warnings == ()
    assert audit(source, generated, _CONFIG) == risk  # seeded: the same inputs, the same result
