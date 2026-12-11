"""Privacy-risk measurements of a generated copy (ticket 104).

These are risk measurements, not a privacy guarantee or proof of anonymity. Each table is
measured on its modelled columns; keys, foreign keys and random text and bytes are fresh
values, so they are left out, which can only raise the exact-copy rate.

- Exact-copy rate: the share of generated rows equal to some source row on those columns.
  Reported, but copies of common combinations are unavoidable, so it does not warn.
- Rare-copy rate: the share of generated rows equal to a fitted row whose combination fewer
  than `rare_label_min_rows` source rows hold. It warns above the 95% Wilson upper bound of
  the natural rate, the same share for held-out rows (ticket 104, amended 2026-12-01), and
  only with `rare_copy_min_held_out_rows` held-out rows (amended 2026-12-05) and as many
  generated rows (issue #146).
- Distance to closest record: the share of generated rows closer to a fitted row than to a
  held-out row, with both sets the same size, and its 95% Wilson interval over the compared
  rows. About 0.5 means the generator does not sit nearer the rows it was fitted on. It warns
  only with `dcr_min_held_out_rows` held-out rows and as many generated rows (issue #146).
- Membership inference (issue 59): a distance attack scores the same fitted and held-out rows
  by their distance to the generated rows, 0 when one equals them, and guesses that the nearer
  row was fitted. Its AUC is the share of (fitted, held-out) pairs it orders right, with a 95%
  bootstrap interval; 0.5 is no signal. Reported only. An exact copy anywhere among the
  generated rows makes a distance 0, so the AUC, like every rate here, compares only between
  runs at the same scale (issue #146).
- Rare labels: labels seen in fewer than `rare_label_min_rows` source rows that still appear.

Risk is reported and never blocks a run. Nothing here returns a value (ADR 0008).
"""

from collections import Counter
from collections.abc import Mapping, Sequence

import numpy as np
from scipy.stats import rankdata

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
_RESAMPLES = 1000  # bootstrap draws for the attack's interval
_CHUNK = 256
_BLOCK = 1 << 20  # generated rows looked up at a time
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
        a, b = np.empty((real.rows, len(names))), np.empty((fake.rows, len(names)))
        numeric = []
        for j, name in enumerate(names):
            a[:, j], b[:, j], is_number = _encode(real.columns[name], fake.columns[name])
            numeric.append(is_number)

        rng = np.random.default_rng([config.seed, index, _AUDIT])
        fitted = np.asarray(generated.fitted[summary.name], dtype=int)
        held = np.setdiff1d(np.arange(real.rows), fitted)
        combo_of, counts, match = _match(a, b)
        size = min(len(held), _SAMPLE)
        compared = b[rng.choice(fake.rows, min(fake.rows, _SAMPLE), replace=False)]
        share = dcr_low = dcr_high = None
        attack: tuple[float | None, ...] = (None, None, None)
        if size:
            members = rng.choice(fitted, size, replace=False)
            others = rng.choice(held, size, replace=False)
            to_fitted, member_gap = _nearest(compared, a[members], numeric)
            to_held, other_gap = _nearest(compared, a[others], numeric)
            closer = np.sum(to_fitted < to_held) + 0.5 * np.sum(to_fitted == to_held)
            share = round(float(closer) / len(compared), _DIGITS)
            # Binomial over the compared rows: it leaves out the spread from sampling the
            # reference rows, so it understates the share's sampling error.
            dcr_low, dcr_high = (round(v, _DIGITS) for v in _wilson(share, len(compared)))
            # An exact copy anywhere counts, not only among the compared generated rows.
            hit = np.zeros(len(counts), dtype=bool)
            hit[match[match >= 0]] = True
            for rows, gap in ((members, member_gap), (others, other_gap)):
                gap[hit[combo_of[rows]]] = 0.0
            pick = rng.integers(size, size=(2, _RESAMPLES, size))
            low, high = np.percentile(_auc(member_gap[pick[0]], other_gap[pick[1]]), [2.5, 97.5])
            attack = tuple(
                round(float(v), _DIGITS) for v in (_auc(member_gap, other_gap), low, high)
            )

        copies, rare_copy, natural = _copy_rates(
            combo_of, counts, match, fitted, held, config.rare_label_min_rows
        )
        copies = round(copies, _DIGITS)
        bound = _wilson(natural, len(held))[1]
        rare = {
            n: _rare(real.columns[n], fake.columns[n], config.rare_label_min_rows)
            for n, is_number in zip(names, numeric, strict=True)
            if not is_number
        }
        table = TablePrivacy(
            table=summary.name,
            columns=names,
            exact_copy_rate=copies,
            dcr_share=share,
            dcr_share_low=dcr_low,
            dcr_share_high=dcr_high,
            compared_rows=len(compared),
            reference_rows=size,
            rare_labels=rare,
            held_out_rows=len(held),
            rare_copy_rate=round(rare_copy, _DIGITS),
            natural_rare_copy_rate=round(natural, _DIGITS),
            rare_copy_bound=round(bound, _DIGITS),
            membership_auc=attack[0],
            membership_auc_low=attack[1],
            membership_auc_high=attack[2],
            generated_rows=fake.rows,
        )
        tables.append(table)
        if rare_copy > bound and table.judged(config.rare_copy_min_held_out_rows):
            warnings.append(PrivacyWarning(kind="exact_copy", table=summary.name))
        if (
            share is not None
            and share > DCR_SHARE_WARNING
            and table.judged(config.dcr_min_held_out_rows)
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


def _rows(m: np.ndarray) -> np.ndarray:
    """Each row as one opaque value, equal only when the bytes are, so whole rows compare
    without a Python object per row (issue 65)."""
    filled = np.ascontiguousarray(np.where(np.isnan(m), np.inf, m))
    return filled.view(np.dtype((np.void, filled.dtype.itemsize * filled.shape[1]))).ravel()


def _match(real: np.ndarray, fake: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Each source row's combination of values, each combination's source row count, and the
    combination each generated row equals (-1 for none). One sort of the source rows and a
    lookup per block of generated rows, so a large table needs no Python object per row."""
    combos, combo_of, counts = np.unique(_rows(real), return_inverse=True, return_counts=True)
    match = np.empty(len(fake), dtype=np.int64)
    for start in range(0, len(fake), _BLOCK):
        made = _rows(fake[start : start + _BLOCK])
        at = np.minimum(np.searchsorted(combos, made), len(combos) - 1)
        match[start : start + len(made)] = np.where(combos[at] == made, at, -1)
    return combo_of, counts, match


def _copy_rates(
    combo_of: np.ndarray,
    counts: np.ndarray,
    match: np.ndarray,
    fitted: np.ndarray,
    held: np.ndarray,
    k: int,
) -> tuple[float, float, float]:
    """The share of generated rows equal to some source row; then the share of generated rows,
    and of held-out rows, equal to a fitted row whose combination of values fewer than k
    source rows hold. The last is what fresh rows from the source's own distribution score."""
    rare_fitted = np.zeros(len(counts), dtype=bool)
    rare_fitted[combo_of[fitted]] = True
    rare_fitted &= counts < k
    copied = match >= 0
    rare_copy = float(np.mean(copied & rare_fitted[np.maximum(match, 0)]))
    natural = float(np.mean(rare_fitted[combo_of[held]])) if len(held) else 0.0
    return float(np.mean(copied)), rare_copy, natural


def _wilson(p: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """The 95% Wilson score interval for a share p over n rows; 0 to 1 when n is 0.
    Unlike p plus or minus two standard errors, it stays inside 0 to 1 and is not empty at 0."""
    if n == 0:
        return 0.0, 1.0
    centre = p + z * z / (2 * n)
    spread = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return max(0.0, float((centre - spread) / scale)), min(1.0, float((centre + spread) / scale))


def _auc(members: np.ndarray, others: np.ndarray) -> np.ndarray:
    """Along the last axis, the share of (member, other) pairs in which the member's distance
    is smaller, ties counted half: the Mann-Whitney U of the others over the pair count."""
    n, m = members.shape[-1], others.shape[-1]
    ranks = rankdata(np.concatenate([members, others], axis=-1), axis=-1)
    return np.asarray((ranks[..., n:].sum(axis=-1) - m * (m + 1) / 2) / (n * m))


def _nearest(
    rows: np.ndarray, reference: np.ndarray, numeric: Sequence[bool]
) -> tuple[np.ndarray, np.ndarray]:
    """Each row's distance to its nearest reference row, then each reference row's to its
    nearest row: the sum over columns of the scaled difference (at most 1) for numbers, 0 or 1
    for labels, and 1 when only one side is null."""
    out = np.empty(len(rows))
    back = np.full(len(reference), np.inf)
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
        back = np.minimum(back, total.min(axis=0))
    return out, back


def _rare(real: Sequence[object], fake: Sequence[object], k: int) -> int:
    """How many labels seen in fewer than k source rows appear in the generated column."""
    counts = Counter(str(v) for v in real if v is not None)
    return sum(1 for label in {str(v) for v in fake if v is not None} if 0 < counts[label] < k)
