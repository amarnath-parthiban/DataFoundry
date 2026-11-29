"""What changed between two snapshot structures. A rename shows as a removal plus an addition."""

from schema_archaeologist.domain.structure import AssetStructure, ColumnStructure, SnapshotStructure


def _nullability(column: ColumnStructure) -> str:
    return "NULL" if column.nullable else "NOT NULL"


def _asset_changes(old: AssetStructure, new: AssetStructure) -> list[str]:
    name = new.qualified_name
    lines = []
    if old.kind != new.kind:
        lines.append(f"~ asset {name}: {old.kind} -> {new.kind}")
    old_columns = {column.name: column for column in old.columns}
    new_columns = {column.name: column for column in new.columns}
    for column_name in sorted(old_columns.keys() | new_columns.keys()):
        before, after = old_columns.get(column_name), new_columns.get(column_name)
        if before is None and after is not None:
            lines.append(f"+ column {name}.{column_name} {after.data_type} {_nullability(after)}")
        elif after is None:
            lines.append(f"- column {name}.{column_name}")
        elif before is not None:
            details = []
            if before.data_type != after.data_type:
                details.append(f"type {before.data_type} -> {after.data_type}")
            if before.nullable != after.nullable:
                details.append(f"{_nullability(before)} -> {_nullability(after)}")
            if details:
                lines.append(f"~ column {name}.{column_name}: {'; '.join(details)}")
    return lines


def diff_structures(old: SnapshotStructure, new: SnapshotStructure) -> tuple[str, ...]:
    """One line per change, prefixed `+` (added), `-` (removed) or `~` (changed).
    Column order is not reported. Empty when nothing reportable changed."""
    lines: list[str] = []
    old_assets = {asset.qualified_name: asset for asset in old.assets}
    new_assets = {asset.qualified_name: asset for asset in new.assets}
    for name in sorted(old_assets.keys() | new_assets.keys()):
        before, after = old_assets.get(name), new_assets.get(name)
        if before is None and after is not None:
            lines.append(f"+ asset {name} ({after.kind})")
        elif after is None:
            lines.append(f"- asset {name}")
        elif before is not None:
            lines.extend(_asset_changes(before, after))

    for label, old_items, new_items in (
        ("key", old.keys, new.keys),
        ("relationship", old.relationships, new.relationships),
    ):
        removed = set(old_items) - set(new_items)
        added = set(new_items) - set(old_items)
        lines.extend(f"- {label} {item.describe()}" for item in old_items if item in removed)
        lines.extend(f"+ {label} {item.describe()}" for item in new_items if item in added)
    return tuple(lines)
