"""Type families: which reflected column types can hold the same values."""

from typing import Literal

TypeFamily = Literal[
    "integer", "decimal", "float", "text", "temporal", "boolean", "uuid", "binary", "other"
]

# Checked in order on the type's base name (before any '('), upper-cased. SQLite's affinity
# rules are substring rules too, so the same table serves both dialects.
_RULES: tuple[tuple[TypeFamily, tuple[str, ...]], ...] = (
    ("other", ("INTERVAL", "POINT")),
    ("boolean", ("BOOL",)),
    ("uuid", ("UUID",)),
    ("integer", ("INT", "SERIAL")),
    ("text", ("CHAR", "TEXT", "CLOB", "STRING", "ENUM")),
    ("binary", ("BLOB", "BYTEA", "BINARY")),
    ("float", ("REAL", "FLOA", "DOUB")),
    ("decimal", ("NUMERIC", "DECIMAL", "MONEY", "NUMBER")),
    ("temporal", ("DATE", "TIME")),
)


def type_family(data_type: str) -> TypeFamily:
    base = data_type.partition("(")[0].strip().upper()
    if base == "BIT":
        return "boolean"
    for family, fragments in _RULES:
        if any(fragment in base for fragment in fragments):
            return family
    return "other"
