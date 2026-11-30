"""What a DataProbe observes in a source's data: ColumnProfiles, containment and key checks.

These are observations, not claims. They hold statistics only, never sample values or rows.
"""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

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
