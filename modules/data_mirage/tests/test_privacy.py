import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from data_mirage.domain import privacy
from data_mirage.domain.generation import Generated, generate
from data_mirage.domain.model import (
    RARE_COPY_MIN_HELD_OUT_ROWS,
    Blueprint,
    Column,
    Family,
    GeneratedTable,
    GenerationConfig,
    Method,
    SourceTable,
    Table,
    TablePrivacy,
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
    # Both copies are of unique fitted rows, and neither held-out row equals a fitted one. With
    # two held-out rows the Wilson bound on that natural rate of 0 is 3.84 / 5.84.
    assert (table.held_out_rows, table.rare_copy_rate, table.natural_rare_copy_rate) == (2, 0.5, 0)
    assert table.rare_copy_bound == pytest.approx(1.96**2 / (2 + 1.96**2), abs=1e-6)
    kinds = {(w.kind, w.column) for w in risk.warnings}
    assert ("rare_label", "c") in kinds
    assert ("exact_copy", None) not in kinds  # too few held-out rows to tell copying apart
    assert ("rare_label", "flag") not in kinds


def test_copies_of_common_combinations_do_not_warn() -> None:
    labels: list[object] = [f"l{i % 5}" for i in range(100)]  # five labels, 20 rows each
    source = {"s.t": SourceTable(100, {"c": labels})}
    risk = audit(source, _generated({"c": labels[::-1]}, {"c": "categorical"}, range(80)), _CONFIG)
    (table,) = risk.tables
    assert (table.exact_copy_rate, table.rare_copy_rate, table.natural_rare_copy_rate) == (1, 0, 0)
    assert risk.warnings == ()


def test_the_distance_share_needs_enough_held_out_rows() -> None:
    real = _normal(50, 0)
    memorized = _generated({n: v[:40] for n, v in real.items()}, _NUMBERS, range(40))
    risk = audit({"s.t": SourceTable(50, real)}, memorized, _CONFIG)
    (table,) = risk.tables
    assert table.held_out_rows == 10
    assert table.dcr_share is not None
    assert table.dcr_share > 0.6  # 10 of the 40 fitted rows are sampled, so not 1
    assert "dcr_share" not in {w.kind for w in risk.warnings}  # 10 < 100 held-out rows
    # Every unique fitted row is copied, but 10 < 125 held-out rows: not judged.
    assert "exact_copy" not in {w.kind for w in risk.warnings}
    strict = GenerationConfig(dcr_min_held_out_rows=10, rare_copy_min_held_out_rows=10)
    assert {"dcr_share", "exact_copy"} <= {
        w.kind for w in audit({"s.t": SourceTable(50, real)}, memorized, strict).warnings
    }


def test_the_rare_copy_minimum_is_where_a_zero_rates_bound_falls_below_the_tolerance() -> None:
    n = RARE_COPY_MIN_HELD_OUT_ROWS
    assert all(privacy._wilson(0.0, m)[1] >= 0.03 for m in range(1, n))
    assert privacy._wilson(0.0, n)[1] < 0.03
    assert GenerationConfig().rare_copy_min_held_out_rows == n


@pytest.mark.parametrize("held", [RARE_COPY_MIN_HELD_OUT_ROWS - 1, RARE_COPY_MIN_HELD_OUT_ROWS])
def test_the_rare_copy_rate_warns_only_with_enough_held_out_rows(held: int) -> None:
    fitted = 4 * held
    values: list[object] = list(range(fitted + held))  # every row unique, so rare
    memorized = _generated({"x": values[:fitted]}, {"x": "marginal"}, range(fitted))
    risk = audit({"s.t": SourceTable(fitted + held, {"x": values})}, memorized, _CONFIG)
    (table,) = risk.tables
    assert (table.held_out_rows, table.rare_copy_rate, table.natural_rare_copy_rate) == (held, 1, 0)
    warned = "exact_copy" in {w.kind for w in risk.warnings}
    assert warned == (held >= RARE_COPY_MIN_HELD_OUT_ROWS)


@pytest.mark.parametrize(
    "generated", [RARE_COPY_MIN_HELD_OUT_ROWS - 1, RARE_COPY_MIN_HELD_OUT_ROWS]
)
def test_a_table_is_judged_only_with_enough_generated_rows(generated: int) -> None:
    # Issue #146: at a scale well below 1, a table with plenty of held-out rows can still
    # have too few generated rows for its rates to say anything.
    held = 2 * RARE_COPY_MIN_HELD_OUT_ROWS
    fitted = 4 * held
    values: list[object] = list(range(fitted + held))  # every row unique, so rare
    copied = _generated({"x": values[:generated]}, {"x": "marginal"}, range(fitted))
    risk = audit({"s.t": SourceTable(fitted + held, {"x": values})}, copied, _CONFIG)
    (table,) = risk.tables
    assert (table.held_out_rows, table.generated_rows, table.rare_copy_rate) == (held, generated, 1)
    enough = generated >= RARE_COPY_MIN_HELD_OUT_ROWS
    assert table.judged(_CONFIG.rare_copy_min_held_out_rows) == enough
    assert ("exact_copy" in {w.kind for w in risk.warnings}) == enough


def test_a_record_without_a_generated_count_is_judged_by_its_held_out_rows() -> None:
    old = TablePrivacy.model_validate(
        {
            "table": "s.t",
            "columns": ["x"],
            "exact_copy_rate": 0,
            "dcr_share": None,
            "compared_rows": 3,
            "reference_rows": 0,
            "rare_labels": {},
            "held_out_rows": 200,
        }
    )
    assert old.generated_rows is None
    assert old.judged(125)
    assert not old.judged(201)


def test_the_membership_auc_is_comparable_only_at_equal_scale() -> None:
    # Issue #146: an exact copy anywhere among the generated rows makes a distance 0, so the
    # same generator's AUC moves with how many rows it generates.
    rows = 1000
    real = _normal(rows, 0)
    fitted = range(800)
    small, large = (
        _generated({n: [*v[:10], *_normal(k, 1)[n]] for n, v in real.items()}, _NUMBERS, fitted)
        for k in (40, 990)
    )
    aucs = [audit({"s.t": SourceTable(rows, real)}, g, _CONFIG).tables[0] for g in (small, large)]
    assert [t.generated_rows for t in aucs] == [50, 1000]
    assert all(t.membership_auc is not None for t in aucs)
    assert aucs[0].membership_auc != aucs[1].membership_auc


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
    # At a share of 1 the Wilson interval over n = 500 compared rows is n / (n + 1.96²) to 1.
    interval = (copied.tables[0].dcr_share_low, copied.tables[0].dcr_share_high)
    assert interval == pytest.approx((500 / (500 + 1.96**2), 1), abs=1e-6)
    assert copied.tables[0].membership_auc == 1  # every fitted row is copied, no held-out row
    assert {w.kind for w in copied.warnings} == {"exact_copy", "dcr_share"}

    new = audit(source, fresh, _CONFIG)
    assert new.tables[0].exact_copy_rate == 0
    assert new.tables[0].dcr_share == pytest.approx(0.5, abs=0.06)
    low, high = new.tables[0].membership_auc_low, new.tables[0].membership_auc_high
    assert low is not None
    assert high is not None
    assert low < 0.5 < high
    assert new.warnings == ()


@settings(max_examples=40, deadline=None)
@given(data=st.data())
def test_the_distance_share_sits_inside_its_interval(data: st.DataObject) -> None:
    rows = data.draw(st.integers(2, 60))
    fitted = range(
        data.draw(st.integers((rows + 1) // 2, rows - 1))
    )  # at least as many as held out
    real = _normal(rows, data.draw(st.integers(0, 100)))
    fake = _generated(_normal(data.draw(st.integers(1, 60)), 101), _NUMBERS, fitted)
    (table,) = audit({"s.t": SourceTable(rows, real)}, fake, _CONFIG).tables
    low, share, high = table.dcr_share_low, table.dcr_share, table.dcr_share_high
    assert low is not None
    assert share is not None
    assert high is not None
    assert 0 <= low <= share <= high <= 1


def test_the_membership_attack_finds_a_planted_leak() -> None:
    # Of 5,000 generated rows, 500 are copies of fitted rows: more than the 2,000 compared.
    real = _normal(5000, 0)
    fitted = range(4000)
    fresh = _normal(4500, 1)
    leaky = _generated({n: real[n][:500] + fresh[n] for n in real}, _NUMBERS, fitted)
    table = audit({"s.t": SourceTable(5000, real)}, leaky, _CONFIG).tables[0]
    # One sampled fitted row in eight has a copy, so the AUC is about 0.5 + 0.5 / 8.
    auc, low, high = table.membership_auc, table.membership_auc_low, table.membership_auc_high
    assert auc is not None
    assert low is not None
    assert high is not None
    assert auc == pytest.approx(0.5625, abs=0.03)
    assert 0.52 < low < auc < high


_CELLS = st.sampled_from([0.0, -0.0, 1.0, 2.5, np.nan])


@settings(max_examples=200, deadline=None)
@given(data=st.data())
def test_copy_rates_match_comparing_each_row_as_bytes(data: st.DataObject) -> None:
    # Issue 65 replaced a Python bytes object per row with numpy; the rates must not move.
    width = data.draw(st.integers(1, 3))
    real = np.asarray(
        data.draw(
            st.lists(st.lists(_CELLS, min_size=width, max_size=width), min_size=1, max_size=30)
        )
    )
    fake = np.asarray(
        data.draw(
            st.lists(st.lists(_CELLS, min_size=width, max_size=width), min_size=1, max_size=30)
        )
    )
    chosen = sorted(data.draw(st.sets(st.integers(0, len(real) - 1), min_size=1)))
    fitted = np.asarray(chosen)
    held = np.setdiff1d(np.arange(len(real)), fitted)
    k = data.draw(st.integers(1, 4))

    def rows(m: np.ndarray) -> list[bytes]:
        return [r.tobytes() for r in np.where(np.isnan(m), np.inf, m)]

    keys, made = rows(real), rows(fake)
    counts = {key: keys.count(key) for key in keys}
    rare_fitted = {keys[i] for i in chosen if counts[keys[i]] < k}
    natural = (
        sum(keys[i] in rare_fitted for i in range(len(real)) if i not in chosen) / len(held)
        if len(held)
        else 0.0
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(privacy, "_BLOCK", 7)  # generated rows looked up over several blocks
        matched = privacy._match(real, fake)
    assert privacy._copy_rates(*matched, fitted, held, k) == (
        sum(r in set(keys) for r in made) / len(made),
        sum(r in rare_fitted for r in made) / len(made),
        natural,
    )


@given(st.lists(st.floats(0, 5), min_size=1), st.lists(st.floats(0, 5), min_size=1))
def test_the_auc_of_swapped_sets_is_its_complement(x: list[float], y: list[float]) -> None:
    auc = float(privacy._auc(np.asarray(x), np.asarray(y)))
    assert 0 <= auc <= 1
    assert auc + float(privacy._auc(np.asarray(y), np.asarray(x))) == pytest.approx(1)


def test_no_holdout_means_no_distance_share() -> None:
    real = _normal(10, 0)
    risk = audit({"s.t": SourceTable(10, real)}, _generated(real, _NUMBERS, range(10)), _CONFIG)
    assert risk.tables[0].dcr_share is None
    assert (risk.tables[0].dcr_share_low, risk.tables[0].dcr_share_high) == (None, None)
    assert risk.tables[0].membership_auc is None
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
