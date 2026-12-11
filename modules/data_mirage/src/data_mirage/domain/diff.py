"""What changed from one SyntheticDataset to another (ticket 110): lineage, config, row counts,
and the Fidelity and Privacy-risk deltas.

Fidelity is summarised by the median of each metric family and Privacy risk by its worst judged
table, as ticket 106's pass bar does. Neither becomes one overall score (ticket 103).
"""

import re
import statistics
from collections.abc import Iterable, Mapping, Sequence
from uuid import UUID

from data_mirage.domain.model import Fidelity, SyntheticDataset, TablePrivacy

# C0 and C1 control characters: a table name comes from the source and goes to a terminal.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _text(value: object) -> str:
    return "none" if value is None else str(value)


def _change(label: str, old: object, new: object) -> str:
    """`label: value` when both are equal, `label: old -> new` otherwise."""
    if old == new:
        return f"{label}: {_text(old)}"
    return f"{label}: {_text(old)} -> {_text(new)}"


def _delta(label: str, old: float | None, new: float | None) -> str:
    line = f"  {label}: {_number(old)} -> {_number(new)}"
    if old is None or new is None:
        return line
    # The delta of the rounded values, so it matches the two numbers shown.
    return f"{line} ({_rounded(_rounded(new) - _rounded(old)):+.3f})"


def _rounded(value: float) -> float:
    return round(value, 3) + 0.0  # `+ 0.0` turns -0.0 into 0.0, so nothing prints as -0.000


def _number(value: float | None) -> str:
    return "none" if value is None else f"{_rounded(value):.3f}"


def _median(values: Sequence[float]) -> float | None:
    return statistics.median(values) if values else None


def _worst(values: Iterable[float | None]) -> float | None:
    return max((v for v in values if v is not None), default=None)


def _fidelity(fidelity: Fidelity) -> dict[str, float | None]:
    return {
        "column": _median([c.score for c in fidelity.columns]),
        "pair": _median([p.score for p in fidelity.pairs]),
        "relationship": _median([r.score for r in fidelity.relationships]),
        "cross pair": _median([p.score for p in fidelity.cross_pairs]),
        "uniqueness preserved": fidelity.uniqueness_preserved,
    }


def _privacy(dataset: SyntheticDataset) -> dict[str, float | None]:
    """The worst of the tables with enough held-out and generated rows to be judged, by the
    dataset's own config, as its warnings are: a tiny lookup table copies itself and would mask
    the rest."""

    def judged(minimum: int) -> list[TablePrivacy]:
        return [t for t in dataset.privacy_risk.tables if t.judged(minimum)]

    tables = judged(dataset.config.dcr_min_held_out_rows)
    return {
        "exact copy rate": _worst(t.exact_copy_rate for t in tables),
        "distance share": _worst(t.dcr_share for t in tables),
        "membership AUC": _worst(t.membership_auc for t in tables),
        "rare-copy rate over its bound": _worst(
            t.rare_copy_rate - t.rare_copy_bound
            for t in judged(dataset.config.rare_copy_min_held_out_rows)
            if t.rare_copy_rate is not None and t.rare_copy_bound is not None
        ),
    }


def diff_datasets(
    old: SyntheticDataset, new: SyntheticDataset, snapshots: Mapping[UUID, UUID]
) -> tuple[str, ...]:
    """One line per fact, `old -> new` where it changed. `snapshots` maps each dataset's
    AnalysisRun ID to that run's SchemaSnapshot ID."""
    lines = [
        _change("dataset", old.id, new.id),
        _change("series", old.series, new.series),
        _change("parent", old.parent_id, new.parent_id),
        _change("source", old.data_source, new.data_source),
        _change("run", old.analysis_run_id, new.analysis_run_id),
        _change("snapshot", snapshots[old.analysis_run_id], snapshots[new.analysis_run_id]),
        _change("data mirage version", old.data_mirage_version, new.data_mirage_version),
        _change("sha256", old.sha256, new.sha256),
    ]
    before, after = old.config.model_dump(), new.config.model_dump()
    config = [f"  {_change(k, before[k], after[k])}" for k in before if before[k] != after[k]]
    lines += ["config:", *config] if config else ["config: unchanged"]

    old_rows = {t.name: t.rows for t in old.tables}
    new_rows = {t.name: t.rows for t in new.tables}
    lines.append(_change("rows", sum(old_rows.values()), sum(new_rows.values())))
    lines += [
        f"  {_change(_CONTROL.sub('', name), old_rows.get(name), new_rows.get(name))}"
        for name in sorted(old_rows.keys() | new_rows.keys())
        if old_rows.get(name) != new_rows.get(name)
    ]

    lines.append("fidelity, median of each metric family:")
    old_fidelity, new_fidelity = _fidelity(old.fidelity), _fidelity(new.fidelity)
    lines += [_delta(k, old_fidelity[k], new_fidelity[k]) for k in old_fidelity]
    lines.append(
        "privacy risk, worst table with enough held-out rows to judge"
        " (risk measurements, not a privacy guarantee):"
    )
    old_privacy, new_privacy = _privacy(old), _privacy(new)
    lines += [_delta(k, old_privacy[k], new_privacy[k]) for k in old_privacy]
    lines.append(
        f"  {_change('warnings', len(old.privacy_risk.warnings), len(new.privacy_risk.warnings))}"
    )
    return tuple(lines)
