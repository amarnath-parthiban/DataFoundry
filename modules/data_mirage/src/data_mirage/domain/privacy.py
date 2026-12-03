"""Privacy-risk measurements of a generated copy (ticket 104).

These are risk measurements, not a privacy guarantee or proof of anonymity. Each table is
measured on its modelled columns; keys, foreign keys and random text are fresh values, so
they are left out, which can only raise the exact-copy rate.

- Exact-copy rate: the share of generated rows equal to some source row on those columns.
  Reported, but copies of common combinations are unavoidable, so it does not warn.
- Rare-copy rate: the share of generated rows equal to a fitted row whose combination fewer
  than `rare_label_min_rows` source rows hold. It warns above the 95% Wilson upper bound of
  the natural rate, the same share for held-out rows (ticket 104, amended 2026-12-01).
- Distance to closest record: the share of generated rows closer to a fitted row than to a
  held-out row, with both sets the same size, and its 95% Wilson interval over the compared
  rows. About 0.5 means the generator does not sit nearer the rows it was fitted on. It warns
  only with `dcr_min_held_out_rows` held-out rows.
- Rare labels: labels seen in fewer than `rare_label_min_rows` source rows that still appear.

Risk is reported and never blocks a run. Nothing here returns a value (ADR 0008).
"""

from collections import Counter
from collections.abc import Mapping, Sequence

import numpy as np

from data_mirage.domain.generation import Generated, as_numbers
from data_mirage.domain.model import (
    GenerationConfig,
    PrivacyRisk,
    PrivacyWarning,
    SourceTable,
    TablePrivacy,
)

DCR_SHARE_WARNING = 0.6
_MEASURED = {"marginal", "categorical"}
_AUDIT = 6  # random stream purpose, after generation's
# shortcut: the distance comparison samples at most this many rows per set, so the share is
# within about 0.02, and the record gives its interval; raise it if a finer share is needed.
_SAMPLE = 2000
_CHUNK = 256
_DIGITS = 6


def audit(
    source: Mapping[str, SourceTable], generated: Generated, config: GenerationConfig
) -> PrivacyRisk:
    fake_tables = {t.name: t for t in generated.tables}
    tables: list[TablePrivacy] = []
    warnings: list[PrivacyWarning] = []
    for index, summary in enumerate(generated.summaries):
        real, fake = source[summary.name], fake_tables[summary.name]
        names = tuple(n for n, m in summary.columns.items() if m in _MEASURED and n in real.columns)
        if not names or not real.rows or not fake.rows:
            continue
        encoded = [_encode(real.columns[n], fake.columns[n]) for n in names]
        a = np.column_stack([e[0] for e in encoded])
        b = np.column_stack([e[1] for e in encoded])
        numeric = [e[2] for e in encoded]

        rng = np.random.default_rng([config.seed, index, _AUDIT])
        fitted = np.asarray(generated.fitted[summary.name], dtype=int)
        held = np.setdiff1d(np.arange(real.rows), fitted)
        size = min(len(held), _SAMPLE)
        compared = b[rng.choice(fake.rows, min(fake.rows, _SAMPLE), replace=False)]
        share = low = high = None
        if size:
            to_fitted = _nearest(compared, a[rng.choice(fitted, size, replace=False)], numeric)
            to_held = _nearest(compared, a[rng.choice(held, size, replace=False)], numeric)
            closer = np.sum(to_fitted < to_held) + 0.5 * np.sum(to_fitted == to_held)
            share = round(float(closer) / len(compared), _DIGITS)
            # Binomial over the compared rows: it leaves out the spread from sampling the
            # reference rows, so it understates the share's sampling error.
            low, high = (round(v, _DIGITS) for v in _wilson(share, len(compared)))

        copies = round(_copy_rate(a, b), _DIGITS)
        rare_copy, natural = _rare_copy_rates(a, b, fitted, held, config.rare_label_min_rows)
        bound = _wilson(natural, len(held))[1]
        rare = {
            n: _rare(real.columns[n], fake.columns[n], config.rare_label_min_rows)
            for n, is_number in zip(names, numeric, strict=True)
            if not is_number
        }
        tables.append(
            TablePrivacy(
                table=summary.name,
                columns=names,
                exact_copy_rate=copies,
                dcr_share=share,
                dcr_share_low=low,
                dcr_share_high=high,
                compared_rows=len(compared),
                reference_rows=size,
                rare_labels=rare,
                held_out_rows=len(held),
                rare_copy_rate=round(rare_copy, _DIGITS),
                natural_rare_copy_rate=round(natural, _DIGITS),
                rare_copy_bound=round(bound, _DIGITS),
            )
        )
        if rare_copy > bound:
            warnings.append(PrivacyWarning(kind="exact_copy", table=summary.name))
        if (
            share is not None
            and share > DCR_SHARE_WARNING
            and len(held) >= config.dcr_min_held_out_rows
        ):
            warnings.append(PrivacyWarning(kind="dcr_share", table=summary.name))
        warnings += [
            PrivacyWarning(kind="rare_label", table=summary.name, column=n)
            for n, count in rare.items()
            if count
        ]
    return PrivacyRisk(tables=tuple(tables), warnings=tuple(warnings))


def _encode(real: Sequence[object], fake: Sequence[object]) -> tuple[np.ndarray, np.ndarray, bool]:
    """Both columns as floats, NaN for null: numbers scaled by the source's range, so a
    difference is at most about 1, or labels as codes. The flag says which."""
    x, y = as_numbers(real), as_numbers(fake)
    if x is not None and y is not None:
        present = x[~np.isnan(x)]
        low = float(present.min()) if present.size else 0.0
        span = float(np.ptp(present)) if present.size else 0.0
        span = span or 1.0
        return (x - low) / span + 0.0, (y - low) / span + 0.0, True  # + 0.0 turns -0.0 into 0.0
    labels = sorted({str(v) for v in [*real, *fake] if v is not None})
    codes = {label: float(i) for i, label in enumerate(labels)}

    def code(values: Sequence[object]) -> np.ndarray:
        return np.asarray([np.nan if v is None else codes[str(v)] for v in values], dtype=float)

    return code(real), code(fake), False


def _rows(m: np.ndarray) -> list[bytes]:
    return [r.tobytes() for r in np.where(np.isnan(m), np.inf, m)]


def _copy_rate(real: np.ndarray, fake: np.ndarray) -> float:
    seen = set(_rows(real))
    return sum(r in seen for r in _rows(fake)) / len(fake)


def _rare_copy_rates(
    real: np.ndarray, fake: np.ndarray, fitted: np.ndarray, held: np.ndarray, k: int
) -> tuple[float, float]:
    """The share of generated rows, then of held-out rows, equal to a fitted row whose
    combination of values fewer than k source rows hold. The second is what fresh rows from
    the source's own distribution score."""
    keys = _rows(real)
    counts = Counter(keys)
    rare_fitted = {keys[i] for i in fitted if counts[keys[i]] < k}
    made = _rows(fake)
    rare_copy = sum(r in rare_fitted for r in made) / len(made)
    natural = sum(keys[i] in rare_fitted for i in held) / len(held) if len(held) else 0.0
    return rare_copy, natural


def _wilson(p: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """The 95% Wilson score interval for a share p over n rows; 0 to 1 when n is 0.
    Unlike p plus or minus two standard errors, it stays inside 0 to 1 and is not empty at 0."""
    if n == 0:
        return 0.0, 1.0
    centre = p + z * z / (2 * n)
    spread = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return max(0.0, float((centre - spread) / scale)), min(1.0, float((centre + spread) / scale))


def _nearest(rows: np.ndarray, reference: np.ndarray, numeric: Sequence[bool]) -> np.ndarray:
    """Each row's distance to its nearest reference row: the sum over columns of the scaled
    difference (at most 1) for numbers, 0 or 1 for labels, and 1 when only one side is null."""
    out = np.empty(len(rows))
    for start in range(0, len(rows), _CHUNK):
        part = rows[start : start + _CHUNK]
        total = np.zeros((len(part), len(reference)))
        for j, is_number in enumerate(numeric):
            a, b = part[:, j][:, None], reference[:, j][None, :]
            diff = np.abs(a - b)
            diff = np.minimum(diff, 1.0) if is_number else (diff > 0).astype(float)
            missing_a, missing_b = np.isnan(a), np.isnan(b)
            total += np.where(
                missing_a & missing_b, 0.0, np.where(missing_a | missing_b, 1.0, diff)
            )
        out[start : start + len(part)] = total.min(axis=1)
    return out


def _rare(real: Sequence[object], fake: Sequence[object], k: int) -> int:
    """How many labels seen in fewer than k source rows appear in the generated column."""
    counts = Counter(str(v) for v in real if v is not None)
    return sum(1 for label in {str(v) for v in fake if v is not None} if 0 < counts[label] < k)
