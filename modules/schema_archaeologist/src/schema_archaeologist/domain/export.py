"""Export a run's accepted claims as DDL, DBML or a Mermaid ER diagram (issue #45).

An exported Key or Relationship is one with an accept Verdict, or, with a minimum confidence,
any selected one at or above it that is not rejected. Claims that match a declared constraint
need no DDL. A Relationship whose evidence shows orphans would fail as a foreign key, so it is
reported through the run's orphaned-values Finding instead.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from schema_archaeologist.domain.candidates import tables
from schema_archaeologist.domain.claims import Claim, Finding
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.sources import SourceKind
from schema_archaeologist.domain.structure import (
    AssetStructure,
    DeclaredKey,
    DeclaredRelationship,
    SnapshotStructure,
)
from schema_archaeologist.domain.types import TypeFamily, type_family
from schema_archaeologist.domain.verdicts import Decision


class ExportFormat(StrEnum):
    SQL = "sql"
    DBML = "dbml"
    MERMAID = "mermaid"


@dataclass(frozen=True)
class Export:
    dialect: SourceKind
    structure: SnapshotStructure
    # The constraints to add, with each Key's kind decided.
    keys: tuple[DeclaredKey, ...]
    relationships: tuple[DeclaredRelationship, ...]
    # Exported Relationships the data contradicts: Findings, not DDL.
    findings: tuple[Finding, ...]


def plan_export(
    dialect: SourceKind,
    structure: SnapshotStructure,
    claims: Sequence[Claim],
    decisions: Mapping[UUID, Decision],
    min_confidence: float | None = None,
) -> Export:
    def wanted(claim: Claim) -> bool:
        decision = decisions.get(claim.id)
        if claim.kind == "finding" or claim.matches_declared or decision == "reject":
            return False
        return decision == "accept" or (
            min_confidence is not None and claim.confidence >= min_confidence
        )

    chosen = [c for c in claims if wanted(c)]
    keys = sorted(
        (c for c in chosen if c.kind == "key"), key=lambda k: (k.asset, -k.confidence, k.columns)
    )
    links = [c for c in chosen if c.kind == "relationship"]
    contradicted = {
        (r.dependent_asset, r.dependent_columns, r.referenced_asset, r.referenced_columns)
        for r in links
        if r.evidence.observations.get("missing_distinct", 0)
    }
    with_primary = {k.asset for k in structure.keys if k.kind == "primary"}
    planned_keys = []
    for key in keys:
        planned_keys.append(
            DeclaredKey(
                asset=key.asset,
                columns=key.columns,
                kind="unique" if key.asset in with_primary else "primary",
            )
        )
        with_primary.add(key.asset)
    return Export(
        dialect=dialect,
        structure=structure,
        keys=tuple(planned_keys),
        relationships=tuple(
            DeclaredRelationship(
                from_asset=r.dependent_asset,
                from_columns=r.dependent_columns,
                to_asset=r.referenced_asset,
                to_columns=r.referenced_columns,
            )
            for r in sorted(links, key=lambda r: r.subject_key)
            if (r.dependent_asset, r.dependent_columns, r.referenced_asset, r.referenced_columns)
            not in contradicted
        ),
        findings=tuple(
            c
            for c in claims
            if c.kind == "finding"
            and c.finding == "orphaned_values"
            and (c.asset, c.columns, c.referenced_asset, c.referenced_columns) in contradicted
        ),
    )


def render(export: Export, output: ExportFormat) -> str:
    if output is ExportFormat.DBML:
        return _dbml(export)
    if output is ExportFormat.MERMAID:
        return _mermaid(export)
    header = "-- Constraints exported by DataFoundry Schema Archaeologist.\n"
    if export.dialect is SourceKind.SQLITE:
        header += (
            "-- SQLite cannot add a constraint to a table, so each table is rebuilt from the\n"
            "-- snapshot: defaults, CHECK constraints, plain indexes and triggers are not kept.\n"
        )
    return header + "".join(f"{statement};\n" for statement in sql_statements(export))


def sql_statements(export: Export) -> list[str]:
    """The DDL that adds the export's constraints, for the source's dialect."""
    if export.dialect not in (SourceKind.POSTGRESQL, SourceKind.SQLITE):
        raise CatalogError(
            f"DDL is exported for PostgreSQL and SQLite sources, not {export.dialect.value}."
            " Export DBML or Mermaid instead."
        )
    if export.dialect is SourceKind.POSTGRESQL:
        return _alter_statements(export.keys, export.relationships)
    touched = {k.asset for k in export.keys} | {r.from_asset for r in export.relationships}
    statements = ["PRAGMA foreign_keys = OFF", "PRAGMA legacy_alter_table = ON"]
    for asset in tables(export.structure):
        if asset.qualified_name not in touched:
            continue
        schema, name = _split(asset.qualified_name)
        rebuilt = f"{_quote(schema)}.{_quote('__export_' + name)}"
        columns = ", ".join(_quote(c.name) for c in asset.columns)
        statements += [
            _create_table(asset, export, rebuilt),
            f"INSERT INTO {rebuilt} SELECT {columns} FROM {_table(asset.qualified_name)}",  # noqa: S608
            f"DROP TABLE {_table(asset.qualified_name)}",
            f"ALTER TABLE {rebuilt} RENAME TO {_quote(name)}",
        ]
    return statements


def shadow_statements(export: Export) -> list[str]:
    """DDL that restores the snapshot's tables and declared constraints, with no data, so the
    export can be tried on a scratch database."""
    structure = export.structure
    if export.dialect is SourceKind.SQLITE:
        empty = Export(export.dialect, structure, (), (), ())
        return [_create_table(a, empty, _table(a.qualified_name)) for a in tables(structure)]
    schemas = sorted({_split(a.qualified_name)[0] for a in tables(structure)})
    empty = Export(export.dialect, structure, (), (), ())
    return (
        [f"CREATE SCHEMA IF NOT EXISTS {_quote(s)}" for s in schemas]
        + [_create_table(a, empty, _table(a.qualified_name)) for a in tables(structure)]
        + _alter_statements((), structure.relationships)
    )


# Shadow column types for PostgreSQL, by family: a source's own types (enums, domains) may not
# exist in the scratch database, and constraints only need comparable types.
_POSTGRES_TYPES: dict[TypeFamily, str] = {
    "integer": "bigint",
    "decimal": "numeric",
    "float": "double precision",
    "text": "text",
    "temporal": "timestamp",
    "boolean": "boolean",
    "uuid": "uuid",
    "binary": "bytea",
    "other": "text",
}


def _create_table(asset: AssetStructure, export: Export, target: str) -> str:
    """A table with the snapshot's columns, its declared constraints and the export's. In
    PostgreSQL, foreign keys are added afterwards, since the referenced table may not exist."""
    sqlite = export.dialect is SourceKind.SQLITE
    parts = [
        f"{_quote(c.name)} "
        f"{c.data_type if sqlite else _POSTGRES_TYPES[type_family(c.data_type)]}"
        f"{'' if c.nullable else ' NOT NULL'}"
        for c in asset.columns
    ]
    for key in _all(export.structure.keys, export.keys):
        if key.asset == asset.qualified_name:
            parts.append(f"{'PRIMARY KEY' if key.kind == 'primary' else 'UNIQUE'} {_list(key)}")
    if sqlite:
        for r in _all(export.structure.relationships, export.relationships):
            if r.from_asset == asset.qualified_name:
                parts.append(
                    f"FOREIGN KEY ({_names(r.from_columns)}) REFERENCES "
                    f"{_quote(_split(r.to_asset)[1])} ({_names(r.to_columns)})"
                )
    return f"CREATE TABLE {target} ({', '.join(parts)})"


def _alter_statements(
    keys: Sequence[DeclaredKey], relationships: Sequence[DeclaredRelationship]
) -> list[str]:
    return [
        f"ALTER TABLE {_table(k.asset)} ADD {'PRIMARY KEY' if k.kind == 'primary' else 'UNIQUE'}"
        f" {_list(k)}"
        for k in keys
    ] + [
        f"ALTER TABLE {_table(r.from_asset)} ADD FOREIGN KEY ({_names(r.from_columns)})"
        f" REFERENCES {_table(r.to_asset)} ({_names(r.to_columns)})"
        for r in relationships
    ]


def _dbml(export: Export) -> str:
    keys = _all(export.structure.keys, export.keys)
    lines = []
    for asset in tables(export.structure):
        schema, name = _split(asset.qualified_name)
        lines.append(f"Table {_string(schema)}.{_string(name)} {{")
        lines += [
            f"  {_string(c.name)} {_string(c.data_type)}{'' if c.nullable else ' [not null]'}"
            for c in asset.columns
        ]
        own = [k for k in keys if k.asset == asset.qualified_name]
        if own:
            lines.append("  indexes {")
            lines += [
                f"    ({', '.join(_string(c) for c in k.columns)})"
                f" [{'pk' if k.kind == 'primary' else 'unique'}]"
                for k in own
            ]
            lines.append("  }")
        lines += ["}", ""]
    for r in _all(export.structure.relationships, export.relationships):
        lines.append(
            f"Ref: {_dbml_columns(r.from_asset, r.from_columns)} > "
            f"{_dbml_columns(r.to_asset, r.to_columns)}"
        )
    return "\n".join(lines) + "\n"


def _dbml_columns(asset: str, columns: tuple[str, ...]) -> str:
    schema, name = _split(asset)
    names = ", ".join(_string(c) for c in columns)
    return f"{_string(schema)}.{_string(name)}.{f'({names})' if len(columns) > 1 else names}"


def _mermaid(export: Export) -> str:
    keys = _all(export.structure.keys, export.keys)
    relationships = _all(export.structure.relationships, export.relationships)
    lines = ["erDiagram"]
    for asset in tables(export.structure):
        lines.append(f"  {_word(asset.qualified_name)} {{")
        for column in asset.columns:
            marks = [
                mark
                for mark, present in (
                    ("PK", any(k.kind == "primary" and _has(k, asset, column.name) for k in keys)),
                    ("UK", any(k.kind == "unique" and _has(k, asset, column.name) for k in keys)),
                    (
                        "FK",
                        any(
                            r.from_asset == asset.qualified_name and column.name in r.from_columns
                            for r in relationships
                        ),
                    ),
                )
                if present
            ]
            lines.append(
                f"    {type_family(column.data_type)} {_word(column.name)}"
                + (f" {', '.join(marks)}" if marks else "")
            )
        lines.append("  }")
    lines += [
        f"  {_word(r.from_asset)} }}o--|| {_word(r.to_asset)} : "
        f'"{", ".join(r.from_columns).replace('"', "'")}"'
        for r in relationships
    ]
    return "\n".join(lines) + "\n"


def _has(key: DeclaredKey, asset: AssetStructure, column: str) -> bool:
    return key.asset == asset.qualified_name and column in key.columns


def _all[T](declared: Sequence[T], exported: Sequence[T]) -> list[T]:
    return [*declared, *(c for c in exported if c not in declared)]


def _split(qualified_name: str) -> tuple[str, str]:
    # shortcut: splits at the first '.', like source_access.table; a schema with '.' is misread
    schema, _, name = qualified_name.partition(".")
    return schema, name


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table(qualified_name: str) -> str:
    schema, name = _split(qualified_name)
    return f"{_quote(schema)}.{_quote(name)}"


def _names(columns: Sequence[str]) -> str:
    return ", ".join(_quote(c) for c in columns)


def _list(key: DeclaredKey) -> str:
    return f"({_names(key.columns)})"


def _string(name: str) -> str:
    """A DBML quoted name; source names are untrusted, so quotes and newlines are escaped."""
    return json.dumps(name, ensure_ascii=False)


def _word(name: str) -> str:
    # shortcut: Mermaid names allow only word characters, so distinct names can collide
    # (`a.b` and `a_b`); upgrade to Mermaid's quoted aliases if a source hits it
    return re.sub(r"\W", "_", name, flags=re.ASCII)
