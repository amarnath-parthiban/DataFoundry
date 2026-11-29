"""A SchemaSnapshot's structure document, its canonical form and content hash."""

import hashlib
import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

STRUCTURE_SCHEMA_VERSION: Literal[1] = 1


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ColumnStructure(_Frozen):
    name: str
    ordinal: int
    data_type: str
    nullable: bool


class AssetStructure(_Frozen):
    """A DataAsset as recorded in one snapshot. `qualified_name` is `<schema>.<name>`."""

    qualified_name: str
    kind: Literal["table", "view", "materialized_view"]
    columns: tuple[ColumnStructure, ...]

    @field_validator("columns")
    @classmethod
    def _in_ordinal_order(cls, columns: tuple[ColumnStructure, ...]) -> tuple[ColumnStructure, ...]:
        names = [column.name for column in columns]
        if len(set(names)) != len(names):
            raise ValueError("column names must be unique within an asset")
        return tuple(sorted(columns, key=lambda column: column.ordinal))


class DeclaredKey(_Frozen):
    """A Key stated in the source's schema: a primary key or a unique constraint or index."""

    asset: str
    columns: tuple[str, ...]
    kind: Literal["primary", "unique"]

    def describe(self) -> str:
        return f"{self.kind} {self.asset} ({', '.join(self.columns)})"


class DeclaredRelationship(_Frozen):
    """A Relationship stated in the source's schema (a foreign key constraint)."""

    from_asset: str
    from_columns: tuple[str, ...]
    to_asset: str
    to_columns: tuple[str, ...]

    def describe(self) -> str:
        return (
            f"{self.from_asset} ({', '.join(self.from_columns)})"
            f" -> {self.to_asset} ({', '.join(self.to_columns)})"
        )


class SnapshotStructure(_Frozen):
    """The whole structure of a DataSource. Construction sorts and dedupes, so equal
    structures are equal values and hash the same whatever order they were read in."""

    schema_version: Literal[1] = STRUCTURE_SCHEMA_VERSION
    assets: tuple[AssetStructure, ...]
    keys: tuple[DeclaredKey, ...] = ()
    relationships: tuple[DeclaredRelationship, ...] = ()

    @field_validator("assets")
    @classmethod
    def _sort_assets(cls, assets: tuple[AssetStructure, ...]) -> tuple[AssetStructure, ...]:
        names = [asset.qualified_name for asset in assets]
        if len(set(names)) != len(names):
            raise ValueError("asset qualified names must be unique")
        return tuple(sorted(assets, key=lambda asset: asset.qualified_name))

    @field_validator("keys")
    @classmethod
    def _sort_keys(cls, keys: tuple[DeclaredKey, ...]) -> tuple[DeclaredKey, ...]:
        return tuple(sorted(set(keys), key=lambda key: (key.asset, key.columns, key.kind)))

    @field_validator("relationships")
    @classmethod
    def _sort_relationships(
        cls, relationships: tuple[DeclaredRelationship, ...]
    ) -> tuple[DeclaredRelationship, ...]:
        return tuple(
            sorted(
                set(relationships),
                key=lambda r: (r.from_asset, r.from_columns, r.to_asset, r.to_columns),
            )
        )

    @property
    def column_count(self) -> int:
        return sum(len(asset.columns) for asset in self.assets)

    def content_hash(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


class SchemaSnapshot(_Frozen):
    id: UUID
    data_source_id: UUID
    taken_at: datetime
    content_hash: str
    structure: SnapshotStructure
