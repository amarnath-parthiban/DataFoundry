"""`diff_datasets` (ticket 110) on hand-built records: what it reports and how it reads."""

import re
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from data_mirage.domain.diff import diff_datasets
from data_mirage.domain.model import (
    Charts,
    ColumnFidelity,
    Fidelity,
    GenerationConfig,
    PrivacyRisk,
    PrivacyWarning,
    SyntheticDataset,
    TablePrivacy,
    TableSummary,
)

RUN = UUID(int=1)
SNAPSHOTS = {RUN: UUID(int=2)}


def _dataset(
    config: GenerationConfig, rows: dict[str, int], score: float, exact: float, warnings: int
) -> SyntheticDataset:
    fidelity = Fidelity(
        generator=config.generator,
        columns=(
            ColumnFidelity(
                table="t", column="x", metric="ks_complement", score=score, null_score=1
            ),
        ),
        pairs=(),
        relationships=(),
    )
    table = TablePrivacy(
        table="t",
        columns=("x",),
        exact_copy_rate=exact,
        dcr_share=None,
        compared_rows=0,
        reference_rows=0,
        rare_labels={},
        held_out_rows=config.dcr_min_held_out_rows,
    )
    # Too few held-out rows to judge: its copies must not show as the worst table's.
    tiny = table.model_copy(update={"table": "tiny", "exact_copy_rate": 1.0, "held_out_rows": 1})
    return SyntheticDataset(
        id=uuid4(),
        analysis_run_id=RUN,
        data_source="shop",
        created_at=datetime.now(UTC),
        trace_id="e" * 32,
        data_mirage_version="0",
        config=config,
        sha256="0" * 64,
        tables=tuple(TableSummary(name=n, rows=r, columns={}) for n, r in rows.items()),
        keys=(),
        relationships=(),
        checks=(),
        fidelity=fidelity,
        baseline_fidelity=fidelity,
        privacy_risk=PrivacyRisk(
            tables=(table, tiny),
            warnings=tuple(PrivacyWarning(kind="exact_copy", table="t") for _ in range(warnings)),
        ),
        charts=Charts(histograms=(), categories=(), correlations=()),
    )


configs = st.builds(
    GenerationConfig,
    seed=st.integers(0, 3),
    generator=st.sampled_from(["gaussian_copula", "independent_marginals"]),
    holdout_share=st.sampled_from([0.2, 0.3]),
    categorical_max_distinct=st.sampled_from([50, 20]),
)


@given(old=configs, new=configs)
def test_the_config_lines_are_exactly_the_fields_that_differ(
    old: GenerationConfig, new: GenerationConfig
) -> None:
    lines = diff_datasets(
        _dataset(old, {"t": 1}, 0.9, 0, 0), _dataset(new, {"t": 1}, 0.9, 0, 0), SNAPSHOTS
    )
    before, after = old.model_dump(), new.model_dump()
    expected = [f"  {k}: {before[k]} -> {after[k]}" for k in before if before[k] != after[k]]
    start = lines.index("config:" if expected else "config: unchanged") + 1
    assert list(lines[start : start + len(expected)]) == expected
    assert lines[start + len(expected)] == "rows: 1"


def test_rows_fidelity_and_privacy_deltas_read_old_to_new() -> None:
    config = GenerationConfig()
    old = _dataset(config, {"a": 10, "b": 5}, 0.9, 0.0, 0)
    new = _dataset(config, {"a": 12, "c": 1}, 0.95, 0.25, 2)
    lines = diff_datasets(old, new, SNAPSHOTS)
    assert lines[lines.index("rows: 15 -> 13") + 1 :][:3] == (
        "  a: 10 -> 12",
        "  b: 5 -> none",
        "  c: none -> 1",
    )
    assert "  column: 0.900 -> 0.950 (+0.050)" in lines
    assert "  pair: none -> none" in lines
    assert "  exact copy rate: 0.000 -> 0.250 (+0.250)" in lines
    assert lines[-1] == "  warnings: 0 -> 2"
    assert "series: none" in lines
    assert "parent: none" in lines


def test_a_table_name_cannot_send_control_characters_to_the_terminal() -> None:
    config = GenerationConfig()
    old = _dataset(config, {"evil\x1b]0;owned\x07\x9b": 1}, 0.9, 0, 0)
    lines = diff_datasets(old, _dataset(config, {}, 0.9, 0, 0), SNAPSHOTS)
    assert "  evil]0;owned: 1 -> none" in lines
    assert not any(re.search(r"[\x00-\x1f\x7f-\x9f]", line) for line in lines)


def test_a_record_refuses_a_series_name_outside_the_rule() -> None:
    record = _dataset(GenerationConfig(), {}, 0.9, 0, 0).model_dump()
    assert SyntheticDataset.model_validate(record | {"series": "nightly-1.b_2"}).series
    for name in ("", "-x", "a/b", "a\n", "x" * 64):
        with pytest.raises(ValidationError):
            SyntheticDataset.model_validate(record | {"series": name})
