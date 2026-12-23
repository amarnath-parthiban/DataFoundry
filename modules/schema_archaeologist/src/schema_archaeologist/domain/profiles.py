"""What a DataProbe observes in a source's data: ColumnProfiles, containment and key checks.

These are observations, not claims. They hold statistics only, never sample values or rows.
"""

from collections import Counter
from collections.abc import Iterable
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

PROFILE_SCHEMA_VERSION: Literal[1] = 1

# A min or max kept in a JSON-safe form: dates and times as ISO 8601 text, bytes as hex.
Scalar = int | float | str | bool | None


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ColumnProfile(_Frozen):
    schema_version: Literal[1] = PROFILE_SCHEMA_VERSION
    asset: str
    column: str
    null_count: int
    distinct_count: int
    min_value: Scalar
    max_value: Scalar
    # Lengths of the value's text form, over non-null values; None when every value is null.
    min_length: int | None
    max_length: int | None
    mean_length: float | None


class AssetProfile(_Frozen):
    asset: str
    row_count: int
    columns: tuple[ColumnProfile, ...]


class InclusionCandidate(_Frozen):
    """A candidate Relationship: are the dependent columns' values contained in the
    referenced columns' values?"""

    dependent_asset: str
    dependent_columns: tuple[str, ...]
    referenced_asset: str
    referenced_columns: tuple[str, ...]

    @model_validator(mode="after")
    def _paired(self) -> Self:
        if not self.dependent_columns or len(self.dependent_columns) != len(
            self.referenced_columns
        ):
            raise ValueError("a candidate pairs the same, non-zero number of columns per side")
        return self


class Containment(_Frozen):
    """Distinct non-null dependent value tuples, and how many of them the referenced side lacks.
    `error` is set, and the counts are zero, when the probe could not compare the columns."""

    candidate: InclusionCandidate
    dependent_distinct: int
    missing_distinct: int
    error: str | None = None

    @property
    def ratio(self) -> float | None:
        """Share of distinct dependent values found on the referenced side; None if undefined."""
        if self.error is not None or self.dependent_distinct == 0:
            return None
        return 1 - self.missing_distinct / self.dependent_distinct

    def holds(self, min_containment: float) -> bool:
        """Contained enough to be a candidate: a ratio of at least `min_containment`, or a
        single missing value among at least two. One stray value in a column of a few values
        (one orphan in `ship_via`) says little, though it takes the ratio well below the bar."""
        ratio = self.ratio
        if ratio is None:
            return False
        return ratio >= min_containment or (self.missing_distinct <= 1 and ratio >= 0.5)


class KeyCheck(_Frozen):
    """Whether a column set identifies the rows of an asset: no nulls and no duplicates."""

    asset: str
    columns: tuple[str, ...]
    row_count: int
    rows_with_null: int
    distinct_count: int

    @property
    def is_unique(self) -> bool:
        return self.rows_with_null == 0 and self.distinct_count == self.row_count


class AttributeAgreement(_Frozen):
    """How often a child column equals a parent column on the rows its Relationship joins.
    Here and below, `error` is set, and the counts are zero, when the probe failed."""

    dependent_asset: str
    dependent_column: str
    referenced_asset: str
    referenced_column: str
    joined_rows: int  # joined rows where both values are present
    equal_rows: int
    error: str | None = None


class HistoryCheck(_Frozen):
    """Overlaps and gaps between one entity's consecutive intervals: counts only."""

    asset: str
    entity: str
    start: str
    end: str
    interval_count: int  # rows with an entity, a start and an end
    entity_count: int
    overlap_count: int  # intervals that start before the previous one ends
    gap_count: int  # intervals that start more than a day after the previous one ends
    error: str | None = None


class Dependency(_Frozen):
    """An approximate functional dependency: how many rows sit in a determinant group whose
    dependent column holds more than one value."""

    asset: str
    determinant: str
    dependent: str
    row_count: int  # rows where the determinant is not null
    determinant_distinct: int
    dependent_distinct: int
    violating_rows: int
    error: str | None = None


class CheckCounts(_Frozen):
    """What became of one kind of check, so that "absent" and "not checked" differ."""

    checked: int = 0  # decided, by the profiles or by a query
    # Left out by a search cap. For composite Keys these are column sets nobody looked at, so
    # some of them would have been ruled out without a check.
    capped: int = 0
    # By the error's class name only: a message can quote a value.
    failed: dict[str, int] = Field(default_factory=dict)

    @classmethod
    def of(cls, errors: Iterable[str | None], capped: int = 0) -> Self:
        """Counts from each check's `error`."""
        outcomes = Counter(errors)
        checked = outcomes.pop(None, 0)
        failed = {name: n for name, n in outcomes.items() if name is not None}
        return cls(checked=checked, capped=capped, failed=failed)


class DataChecks(_Frozen):
    """What the Findings that need a second look at the data are derived from."""

    parent_key_checks: tuple[KeyCheck, ...] = ()
    agreements: tuple[AttributeAgreement, ...] = ()
    histories: tuple[HistoryCheck, ...] = ()
    dependencies: tuple[Dependency, ...] = ()
    counts: dict[str, CheckCounts] = Field(default_factory=dict)  # by kind of check
