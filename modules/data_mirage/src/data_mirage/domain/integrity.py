"""Relational checks on generated data (ticket 103): any violation is a bug, so the run fails."""

from collections.abc import Mapping, Sequence

from data_mirage.domain.model import GeneratedTable, IntegrityCheck, Key, Relationship


def _tuples(table: GeneratedTable, columns: Sequence[str]) -> list[tuple[object, ...]]:
    rows = zip(*(table.columns[c] for c in columns), strict=True)
    return [row for row in rows if None not in row]


def check_integrity(
    tables: Mapping[str, GeneratedTable],
    keys: Sequence[Key],
    relationships: Sequence[Relationship],
) -> tuple[IntegrityCheck, ...]:
    """Duplicate non-null tuples per Key; child tuples with no parent per Relationship."""
    checks = []
    for key in keys:
        found = _tuples(tables[key.table], key.columns)
        checks.append(
            IntegrityCheck(
                kind="key_violations",
                subject=key.describe(),
                violations=len(found) - len(set(found)),
            )
        )
    for relationship in relationships:
        parents = set(_tuples(tables[relationship.parent], relationship.parent_columns))
        children = _tuples(tables[relationship.child], relationship.child_columns)
        checks.append(
            IntegrityCheck(
                kind="orphaned_values",
                subject=relationship.describe(),
                violations=sum(child not in parents for child in children),
            )
        )
    return tuple(checks)
