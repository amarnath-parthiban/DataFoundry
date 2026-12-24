"""What Data Mirage generates from and what it records (GLOSSARY.md: SyntheticDataset).

The blueprint carries structure only. Source and generated values live in `SourceTable` and
`GeneratedTable`, which are never logged or stored in a record (ADR 0008).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

DATASET_SCHEMA_VERSION: Literal[1] = 1
# A DatasetVersion series name follows the rule for source names (ticket 110).
SERIES_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$"
# The fewest held-out rows at which the 95% Wilson upper bound of a natural rare-copy rate of 0
# is below a tolerance of 0.03, so that chance alone rarely crosses it (ticket 104, amended
# 2026-12-05). test_privacy.py checks the derivation.
RARE_COPY_MIN_HELD_OUT_ROWS = 125
# The most rows one run generates unless `--max-rows` says otherwise (issue #57): about 10 GB of
# memory at roughly 1 KB a row, above TPC-H SF1's 8.7 million rows (issue 65).
MAX_ROWS = 10_000_000
# The smallest epsilon the `dp` generator takes (ticket 109): far below any useful budget, and
# far above where its noise scale, 2 / epsilon times the pairs, would overflow.
MIN_EPSILON = 1e-6

# Schema Archaeologist's type families, by reflected type name.
Family = Literal[
    "integer", "decimal", "float", "text", "temporal", "boolean", "uuid", "binary", "other"
]
UNSUPPORTED: frozenset[str] = frozenset({"other"})

# How a column's values were made.
Method = Literal["key", "foreign_key", "marginal", "categorical", "random", "not_generated"]
# The shape of a random text column's values, which picks its built-in generator (issue #61).
TextKind = Literal["email", "url", "postal_code", "phone", "person_name", "free_text"]

# Which generator made the rows; `sdv` needs the optional `sdv` extra (ADR 0011), and `dp` is
# an experiment with differential privacy (ticket 109, ADR 0013).
GeneratorName = Literal["gaussian_copula", "independent_marginals", "sdv", "dp"]

# A table's role in its AnalysisRun (ticket 016), as Schema Archaeologist's api names it.
Role = Literal["lookup", "junction", "fact", "history", "entity"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SourceRef(_Frozen):
    """Where the source lives. The URL never holds a password."""

    name: str
    kind: Literal["postgresql", "sqlite", "mysql", "duckdb", "files"]
    url: str
    password_env: str | None


class Column(_Frozen):
    name: str
    data_type: str
    family: Family
    nullable: bool

    @property
    def supported(self) -> bool:
        return self.family not in UNSUPPORTED


class Table(_Frozen):
    """A base table; `name` is `<schema>.<name>`."""

    name: str
    columns: tuple[Column, ...]

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)


class Key(_Frozen):
    table: str
    columns: tuple[str, ...]
    primary: bool = False

    def describe(self) -> str:
        return f"{self.table} ({', '.join(self.columns)})"


class Relationship(_Frozen):
    child: str
    child_columns: tuple[str, ...]
    parent: str
    parent_columns: tuple[str, ...]

    def describe(self) -> str:
        return (
            f"{self.child} ({', '.join(self.child_columns)})"
            f" -> {self.parent} ({', '.join(self.parent_columns)})"
        )


class Blueprint(_Frozen):
    """The tables of one AnalysisRun's snapshot with the Keys and Relationships that drive
    generation: declared ones plus inferred ones without a `reject` Verdict (ticket 102)."""

    tables: tuple[Table, ...]
    keys: tuple[Key, ...] = ()
    relationships: tuple[Relationship, ...] = ()
    # Each table's role from the run's role claims, rejected ones left out (issue #57).
    roles: dict[str, Role] = {}


class TableRule(_Frozen):
    """Whether a table's row count follows the scale, and why: its role, `keep_option` when
    `--keep` names it, or `no_role` when the run has no role claim for it (issue #57)."""

    rule: Literal["keep", "scale"]
    reason: Role | Literal["keep_option", "no_role"]


class GenerationConfig(_Frozen):
    schema_version: Literal[1] = DATASET_SCHEMA_VERSION
    seed: int = Field(default=0, ge=0)
    # The independent-marginals baseline is measured beside every copula run (ticket 103).
    generator: GeneratorName = "gaussian_copula"
    # Share of each table's rows held out of fitting, for the privacy audit (ticket 104).
    holdout_share: float = Field(default=0.2, ge=0, lt=1)
    # Text with at most this many distinct values is categorical (ticket 101).
    categorical_max_distinct: int = Field(default=50, ge=1)
    # Labels seen in fewer source rows than this are never generated (ticket 104); `dp` drops
    # values under this many noisy rows instead, so a rare one can survive (ticket 109).
    rare_label_min_rows: int = Field(default=5, ge=1)
    # The distance-to-closest-record share warns only with at least this many held-out rows;
    # below it the share is noise (ticket 104, amended 2026-12-01).
    dcr_min_held_out_rows: int = Field(default=100, ge=1)
    # The rare-copy rate warns only with at least this many held-out rows (ticket 104, amended
    # 2026-12-05): a separate rule from the distance share's.
    rare_copy_min_held_out_rows: int = Field(default=RARE_COPY_MIN_HELD_OUT_ROWS, ge=1)
    # Issue #57: each table's row count is the source's times `scale`, unless its rule keeps
    # the source's count; a table missing from `table_rules` scales. Records written before it
    # have scale 1 and no rules.
    scale: float = Field(default=1, gt=0, allow_inf_nan=False)
    table_rules: dict[str, TableRule] = {}
    # Generation is refused when the scaled row counts add up to more than this.
    max_rows: int = Field(default=MAX_ROWS, ge=1)
    # The `dp` generator's privacy-loss budget per table (ticket 109); only it takes one.
    # Finite, and not so small that the noise scale overflows.
    epsilon: float | None = Field(default=None, ge=MIN_EPSILON, allow_inf_nan=False)

    @model_validator(mode="after")
    def _epsilon_only_for_dp(self) -> "GenerationConfig":
        if (self.generator == "dp") != (self.epsilon is not None):
            raise ValueError("The dp generator needs an epsilon, and only it takes one.")
        return self


class TextClass(_Frozen):
    """A random text column's Text class. `shares` is its Evidence: the share of fitted values
    each class's pattern matches, zero shares left out."""

    kind: TextKind
    shares: dict[TextKind, float]


class TableSummary(_Frozen):
    name: str
    rows: int
    columns: dict[str, Method]
    # Why each `not_generated` column is null (issue #54); empty in records written before it.
    reasons: dict[str, str] = {}
    # Each random text column's Text class (issue #61); empty in records written before it.
    text_classes: dict[str, TextClass] = {}


class IntegrityCheck(_Frozen):
    kind: Literal["orphaned_values", "key_violations"]
    subject: str
    violations: int


class ColumnFidelity(_Frozen):
    """1 - KS statistic for numbers and dates, 1 - total variation distance for categories;
    `null_score` is 1 - the difference in null rates. 1 is identical (ticket 103)."""

    table: str
    column: str
    metric: Literal["ks_complement", "tv_complement"]
    score: float
    null_score: float


class PairFidelity(_Frozen):
    """1 - |Δ Spearman correlation| / 2 for two numeric columns, contingency similarity
    (1 - total variation distance of the joint labels) for two categorical columns."""

    table: str
    columns: tuple[str, str]
    metric: Literal["correlation_similarity", "contingency_similarity"]
    score: float


class CrossPairFidelity(_Frozen):
    """A parent column against a child column, over the child rows joined to their parent
    through a Relationship: the same similarities as `PairFidelity` (issue 55)."""

    relationship: str
    columns: tuple[str, str]  # the parent's column, then the child's
    metric: Literal["correlation_similarity", "contingency_similarity"]
    score: float


class RelationshipFidelity(_Frozen):
    """1 - KS statistic between the source's and the copy's children-per-parent counts."""

    relationship: str
    score: float


class UniqueColumn(_Frozen):
    """A number, date, time or boolean column whose non-null fitted values all differ, over at
    least two of them, so it is generated as unique; and whether the copy's non-null values all
    differ too (issue 53)."""

    table: str
    column: str
    kept: bool


class DateOrder(_Frozen):
    """Two date or datetime columns, the first never after the second in any fitted source row
    where both have a value: two of a table's columns, or a parent's and a child's across a
    Relationship. `violation_rate` is the share of the copy's rows with both values where the
    first is after the second; None when there are none (issue 62)."""

    table: str  # the table of the second column, the child's across a Relationship
    relationship: str | None = None
    columns: tuple[str, str]
    violation_rate: float | None = Field(ge=0, le=1)


class Seasonality(_Frozen):
    """A date or datetime column's shares per weekday and per month, copy against source, as
    1 - total variation distance; days are UTC days (issue 62)."""

    table: str
    column: str
    weekday_score: float = Field(ge=0, le=1)
    month_score: float = Field(ge=0, le=1)


class Fidelity(_Frozen):
    """One generator's named metrics. There is deliberately no overall score (ticket 103)."""

    generator: GeneratorName
    columns: tuple[ColumnFidelity, ...]
    pairs: tuple[PairFidelity, ...]
    relationships: tuple[RelationshipFidelity, ...]
    cross_pairs: tuple[CrossPairFidelity, ...] = ()  # absent from records before issue 55
    # Issue 53: the columns generated as unique, and the share of them the copy keeps unique
    # (None without any). Both None in records written before it.
    unique_columns: tuple[UniqueColumn, ...] | None = None
    uniqueness_preserved: float | None = Field(default=None, ge=0, le=1)
    # Issue 62: both None in records written before it.
    date_orders: tuple[DateOrder, ...] | None = None
    seasonality: tuple[Seasonality, ...] | None = None


class TablePrivacy(_Frozen):
    """One table's privacy-risk measurements over its modelled columns (ticket 104)."""

    table: str
    columns: tuple[str, ...]
    # Share of generated rows equal to some source row on `columns`.
    exact_copy_rate: float = Field(ge=0, le=1)
    # Distance to closest record: share of compared rows closer to a fitted row than to a
    # held-out row, over equal-sized sets; about 0.5 is good. None without held-out rows.
    dcr_share: float | None = Field(ge=0, le=1)
    # 95% Wilson score interval of `dcr_share` over the compared rows (issue #66); None without
    # held-out rows and in records written before it.
    dcr_share_low: float | None = Field(default=None, ge=0, le=1)
    dcr_share_high: float | None = Field(default=None, ge=0, le=1)
    compared_rows: int  # generated rows in the distance comparison
    reference_rows: int  # fitted rows and held-out rows, each
    # Per label column: how many labels seen in fewer than `rare_label_min_rows` source rows
    # appear in the generated rows. A count, never the labels.
    rare_labels: dict[str, int]
    # Ticket 104, amended 2026-12-01; None in records written before it. Both rates match
    # against the fitted rows only, and count a row only when its combination of values is held
    # by fewer than `rare_label_min_rows` source rows.
    held_out_rows: int | None = Field(default=None, ge=0)
    rare_copy_rate: float | None = Field(default=None, ge=0, le=1)  # generated rows
    natural_rare_copy_rate: float | None = Field(default=None, ge=0, le=1)  # held-out rows
    # Upper end of the 95% Wilson score interval of the natural rate; above it, a warning.
    rare_copy_bound: float | None = Field(default=None, ge=0, le=1)
    # Issue 59: AUC of a distance attack telling the sampled fitted rows from the held-out ones
    # by their distance to the generated rows; 0.5 is no signal. With its 95% bootstrap
    # interval. None without held-out rows, and in records written before it.
    membership_auc: float | None = Field(default=None, ge=0, le=1)
    membership_auc_low: float | None = Field(default=None, ge=0, le=1)
    membership_auc_high: float | None = Field(default=None, ge=0, le=1)
    # Issue #146: the table's generated rows, behind every rate above; None in records written
    # before it. At a scale well below 1 they can be too few to judge a table by.
    generated_rows: int | None = Field(default=None, ge=0)

    def judged(self, minimum: int) -> bool:
        """Whether held-out and generated rows both reach `minimum`, so a rate here can warn."""
        return (self.held_out_rows or 0) >= minimum and (
            self.generated_rows is None or self.generated_rows >= minimum
        )


class PrivacyWarning(_Frozen):
    kind: Literal["exact_copy", "dcr_share", "rare_label"]
    table: str
    column: str | None = None


class PrivacyRisk(_Frozen):
    """Risk measurements, not a privacy guarantee or proof of anonymity. Reported, never
    blocking (ticket 104)."""

    tables: tuple[TablePrivacy, ...]
    warnings: tuple[PrivacyWarning, ...]


class Histogram(_Frozen):
    """Shares of a numeric or temporal column's non-null values per bin, source beside copy.
    Edges are multiples of a rounded step around the k-th smallest and k-th largest source
    values, so they reveal no extreme value; values beyond them count in the end bins
    (ticket 104)."""

    table: str
    column: str
    edges: tuple[str, ...]  # len(source) + 1 labels
    source: tuple[float, ...]
    synthetic: tuple[float, ...]


class CategoryShares(_Frozen):
    """Shares of a label column's non-null values for the most frequent labels seen in at
    least k source rows; every other label counts as other (ticket 104)."""

    table: str
    column: str
    labels: tuple[str, ...]
    source: tuple[float, ...]
    synthetic: tuple[float, ...]
    other_source: float
    other_synthetic: float


class Correlations(_Frozen):
    """Spearman correlations between one table's numeric and temporal modelled columns, for
    the source and the copy. None where a column is constant or too sparse."""

    table: str
    columns: tuple[str, ...]
    source: tuple[tuple[float | None, ...], ...]
    synthetic: tuple[tuple[float | None, ...], ...]


class Charts(_Frozen):
    """Aggregates of the source and the copula's copy for the report. They hold labels seen
    in at least k source rows and rounded bin edges, never a row."""

    histograms: tuple[Histogram, ...]
    categories: tuple[CategoryShares, ...]
    correlations: tuple[Correlations, ...]


class SyntheticDataset(_Frozen):
    """One generated copy of a source, immutable (rule 10). It holds no rows: only scores,
    counts and the report's aggregate `charts`."""

    schema_version: Literal[1] = DATASET_SCHEMA_VERSION
    id: UUID
    analysis_run_id: UUID
    data_source: str
    created_at: datetime
    trace_id: str
    data_mirage_version: str
    # The Git commit of the code that made this, with "-dirty" after it when that code had
    # uncommitted changes. None outside a checkout, and in records from before it was kept.
    code_commit: str | None = None
    config: GenerationConfig
    sha256: str
    tables: tuple[TableSummary, ...]
    keys: tuple[Key, ...]
    relationships: tuple[Relationship, ...]
    checks: tuple[IntegrityCheck, ...]
    fidelity: Fidelity
    # The independent-marginals baseline, fitted and measured unless the run was told not to;
    # its rows are never written (ticket 103).
    baseline_fidelity: Fidelity | None
    privacy_risk: PrivacyRisk
    charts: Charts
    # A DatasetVersion's series and the series' latest version when it was generated (ticket
    # 110). Both None outside a series and in records written before it; parent_id is None for
    # a series' first version.
    series: str | None = Field(default=None, pattern=SERIES_PATTERN)
    parent_id: UUID | None = None


@dataclass(frozen=True)
class SourceTable:
    """A source table's row count and its supported columns' values, in one stable order."""

    rows: int
    columns: Mapping[str, Sequence[object]]


@dataclass(frozen=True)
class GeneratedTable:
    name: str
    columns: dict[str, list[object]]

    @property
    def rows(self) -> int:
        return len(next(iter(self.columns.values()), []))
