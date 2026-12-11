"""The Catalog port: what validation knows of a source, as plain values (ticket 408).

An adapter fills it from Schema Archaeologist's `api`; validation never imports that module.
"""

import hashlib
import json
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

# Schema Archaeologist's type families (ticket 404), repeated so validation needs no import.
Family = Literal[
    "integer", "decimal", "float", "text", "temporal", "boolean", "uuid", "binary", "other"
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ColumnInfo(_Frozen):
    name: str
    data_type: str
    family: Family
    nullable: bool


class TableInfo(_Frozen):
    """A table or view of the snapshot. `keys` are its declared Keys and those a person
    accepted with a Verdict; `findings` describe Schema Archaeologist's Findings on it."""

    qualified_name: str
    columns: tuple[ColumnInfo, ...]
    keys: tuple[tuple[str, ...], ...] = ()
    findings: tuple[str, ...] = ()

    def structure_hash(self) -> str:
        """SHA-256 of the columns, types and nullability: what a run checks has not changed."""
        structure = [[c.name, c.data_type, c.nullable] for c in self.columns]
        canonical = json.dumps(structure, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()


class SourceInfo(_Frozen):
    """A registered DataSource and its latest snapshot."""

    name: str
    kind: str
    snapshot_id: str | None
    tables: tuple[TableInfo, ...] = ()

    def table(self, qualified_name: str) -> TableInfo | None:
        return next((t for t in self.tables if t.qualified_name == qualified_name), None)


class Catalog(Protocol):
    def source(self, name: str) -> SourceInfo | None:
        """The registered DataSource named `name`, or None if there is none."""
        ...
