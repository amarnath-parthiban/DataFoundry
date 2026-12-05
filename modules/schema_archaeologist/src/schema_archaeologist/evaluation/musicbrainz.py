"""MusicBrainz's sample data dump as one SQLite file, for the sealed holdout (ticket 015).

MetaBrainz publishes the sample as one `.tar.xz` archive of PostgreSQL `COPY` text files, one per
table under `mbdump/`, and the schema as SQL scripts in the musicbrainz-server repository. Nothing
here runs those scripts. `parse_schema` refuses a script holding anything but schema declarations
(tables, indexes, constraints, sequences, types, comments, and transaction and `SET` lines), or
anything the PostgreSQL benchmarks' tripwire refuses, and reads only
tables, primary keys, unique constraints, plain unique indexes and foreign keys from it. Partial
and expression indexes declare no Key, so they are skipped. `build_sqlite` writes the tables that
have a data file in the archive, with those declarations, and streams their rows in without
unpacking the archive to disk. It reads only regular files, within caps on a row's length and
on the archive's unpacked size.

Errors name no table or column, and nothing here prints: nobody looks at the holdout before a
release scores it.
"""

import re
import sqlite3
import tarfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from schema_archaeologist.evaluation.benchmarks import BenchmarkError
from schema_archaeologist.evaluation.postgres import check_statement

ForeignKey = tuple[tuple[str, ...], str, tuple[str, ...]]
# The archive's small text files that say which dump it is.
METADATA = ("SCHEMA_SEQUENCE", "TIMESTAMP")
# Caps on what the untrusted archive may unpack to: one row, and every file together (ticket 015
# allowed the holdout about 20 GB of disk).
MAX_LINE = 1 << 26
MAX_UNPACKED = 20 * 10**9

_ALLOWED = re.compile(
    r"(?:CREATE (?:TABLE|(?:UNIQUE )?INDEX|SEQUENCE|TYPE)|ALTER TABLE|COMMENT ON|BEGIN|COMMIT"
    r"|SET)\b",
    re.IGNORECASE,
)
_META = re.compile(r"\\set ON_ERROR_STOP\b")
_ESCAPE_STRING = re.compile(r"(?<!\w)[eE]'")
_TABLE = re.compile(r"CREATE TABLE (?:IF NOT EXISTS )?([^\s(]+) ?\((.*)\)[^)]*", re.I | re.S)
_ADD = re.compile(r"ALTER TABLE (?:ONLY )?([^\s(]+) ADD (.*)", re.IGNORECASE)
_CONSTRAINT = re.compile(
    r"(?:CONSTRAINT \S+ )?(PRIMARY KEY|UNIQUE|FOREIGN KEY) ?\(([^)]*)\)(.*)", re.IGNORECASE
)
_REFERENCES = re.compile(r"\bREFERENCES ([^\s(]+) ?(?:\(([^)]*)\))?", re.IGNORECASE)
_UNIQUE_INDEX = re.compile(
    r"CREATE UNIQUE INDEX (?:CONCURRENTLY )?(?:IF NOT EXISTS )?\S+ ON (?:ONLY )?([^\s(]+) "
    r"?(?:USING \w+ ?)?\(([^)]*)\)(.*)",
    re.IGNORECASE,
)
_BARE = re.compile(r'"[^"]+"|\w+')
_MODIFIERS = {
    "NOT", "NULL", "DEFAULT", "CHECK", "CONSTRAINT", "REFERENCES", "PRIMARY", "UNIQUE",
    "COLLATE", "GENERATED",
}  # fmt: skip
_TABLE_CONSTRAINTS = {"CONSTRAINT", "CHECK", "PRIMARY", "UNIQUE", "FOREIGN", "EXCLUDE", "LIKE"}
_TYPES = {
    "smallint": "SMALLINT", "int2": "SMALLINT", "smallserial": "SMALLINT",
    "integer": "INTEGER", "int": "INTEGER", "int4": "INTEGER", "serial": "INTEGER",
    "bigint": "BIGINT", "int8": "BIGINT", "bigserial": "BIGINT",
    "boolean": "BOOLEAN", "bool": "BOOLEAN", "real": "REAL", "float4": "REAL",
    "double precision": "DOUBLE", "float8": "DOUBLE", "float": "DOUBLE",
    "numeric": "NUMERIC", "decimal": "NUMERIC", "date": "DATE",
    "char": "CHAR", "character": "CHAR", "text": "TEXT",
}  # fmt: skip
_ESCAPE = re.compile(r"\\(?:([0-7]{1,3})|x([0-9a-fA-F]{1,2})|(.))", re.DOTALL)
_ESCAPED = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}


@dataclass
class Table:
    columns: list[tuple[str, str]]  # name and SQLite type, in the dump's column order
    primary_key: tuple[str, ...] = ()
    uniques: list[tuple[str, ...]] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)


def statements(script: str) -> list[str]:
    """The script's statements without comments, whitespace collapsed. Refuses any line starting
    with a psql meta-command other than `\\set ON_ERROR_STOP`; outside quotes, any `$$`, `/*` or
    backslash, and an escaped quote inside an `E'...'` string, which this splitter does not read;
    and any statement that is not a schema declaration or that the PostgreSQL benchmarks'
    tripwire refuses."""
    unread = BenchmarkError("Refusing a schema script with SQL this parser does not read.")
    lines = []
    for line in script.splitlines():
        if line.lstrip().startswith("\\"):
            if not _META.match(line.lstrip()):
                raise BenchmarkError("Refusing a schema script with a psql meta-command.")
            continue
        lines.append(line)
    text = "\n".join(lines)
    found: list[str] = []
    current: list[str] = []
    quote: str | None = None  # the quote character of the string or identifier we are in
    escapes = False  # in an E'...' string, where a backslash escapes the next character
    index = 0
    while index < len(text):
        char = text[index]
        if quote is None:
            if text.startswith("--", index):
                index = text.find("\n", index)
                if index < 0:
                    break
                continue
            if text.startswith(("$$", "/*", "\\"), index):
                raise unread
            if char == ";":
                found.append(" ".join("".join(current).split()))
                current = []
                index += 1
                continue
            if char in "'\"":
                quote = char
                escapes = index > 0 and _ESCAPE_STRING.match(text, index - 1) is not None
        elif escapes and char == "\\":
            if text[index + 1 : index + 2] == "'":
                raise unread
            current.append(text[index : index + 2])
            index += 2
            continue
        elif char == quote:
            quote = None
        current.append(char)
        index += 1
    found.append(" ".join("".join(current).split()))
    kept = [s for s in found if s]
    refused = sum(1 for s in kept if not _ALLOWED.match(s))
    if refused:
        raise BenchmarkError(f"Refusing a schema script with {refused} non-schema statements.")
    for statement in kept:
        try:
            check_statement(statement)
        except BenchmarkError:
            raise BenchmarkError("Refusing a schema script the tripwire refuses.") from None
    return kept


def parse_schema(scripts: Iterable[str]) -> dict[str, Table]:
    """Each table's columns and declared Keys and Relationships, from the schema scripts."""
    tables: dict[str, Table] = {}
    later: list[tuple[str, str]] = []  # (table, constraint), once every table is known
    for statement in (s for script in scripts for s in statements(script)):
        if match := _TABLE.fullmatch(statement):
            name = _name(match.group(1))
            tables[name] = Table(columns=[])
            for part in _top_level(match.group(2)):
                if part.split(" ")[0].upper() in _TABLE_CONSTRAINTS:
                    later.append((name, part))
                else:
                    later += _column(tables[name], name, part)
        elif match := _ADD.fullmatch(statement):
            later.append((_name(match.group(1)), match.group(2)))
        elif (match := _UNIQUE_INDEX.fullmatch(statement)) and "WHERE" not in match[3].upper():
            columns = [c.strip() for c in match.group(2).split(",")]
            if all(_BARE.fullmatch(c) for c in columns):
                later.append((_name(match.group(1)), f"UNIQUE ({', '.join(columns)})"))
    for name, text in later:
        if name in tables and (match := _CONSTRAINT.fullmatch(text)):
            _declare(tables, tables[name], match.group(1).upper(), _names(match[2]), match[3])
    return tables


def _column(table: Table, name: str, part: str) -> list[tuple[str, str]]:
    """Adds the column; returns its inline declarations as table constraints."""
    words = part.split(" ")
    column = _name(words[0])
    kind = []
    for word in words[1:]:
        if word.upper() in _MODIFIERS:
            break
        kind.append(word)
    table.columns.append((column, _sqlite_type(" ".join(kind))))
    rest, quoted = part.upper(), _quote(column)
    found = []
    if "PRIMARY KEY" in rest:
        found.append((name, f"PRIMARY KEY ({quoted})"))
    if re.search(r"\bUNIQUE\b", rest):
        found.append((name, f"UNIQUE ({quoted})"))
    if reference := _REFERENCES.search(part):
        found.append((name, f"FOREIGN KEY ({quoted}) {reference.group(0)}"))
    return found


def _declare(
    tables: dict[str, Table], table: Table, kind: str, columns: tuple[str, ...], rest: str
) -> None:
    if kind == "PRIMARY KEY":
        table.primary_key = columns
    elif kind == "UNIQUE":
        table.uniques.append(columns)
    elif reference := _REFERENCES.search(rest):
        parent = _name(reference.group(1))
        theirs = _names(reference.group(2)) if reference.group(2) else None
        if theirs is None and parent in tables:
            theirs = tables[parent].primary_key  # REFERENCES without columns: the parent's PK
        if theirs:
            table.foreign_keys.append((columns, parent, theirs))


def _top_level(body: str) -> list[str]:
    """The comma-separated parts of a table body, outside parentheses and quotes. `statements`
    has refused the one escaped quote that would break this quote tracking."""
    parts, depth, start, quote = [], 0, 0, ""
    for index, char in enumerate(body):
        if char in "'\"" and quote in ("", char):
            quote = "" if quote else char
        elif not quote and char in "()":
            depth += 1 if char == "(" else -1
        elif not quote and char == "," and depth == 0:
            parts.append(body[start:index].strip())
            start = index + 1
    parts.append(body[start:].strip())
    return [p for p in parts if p]


def _name(raw: str) -> str:
    """An identifier as PostgreSQL stores it: schema dropped, unquoted names lower-cased."""
    raw = raw.strip().rsplit(".", 1)[-1]
    return raw[1:-1] if raw.startswith('"') else raw.lower()


def _names(raw: str) -> tuple[str, ...]:
    return tuple(_name(c) for c in raw.split(","))


def _sqlite_type(postgres: str) -> str:
    """A SQLite type the reflection reads into the same type family. Arrays, enums, UUIDs,
    JSON and other types SQLite has no name for are kept as text."""
    name, _, size = postgres.lower().partition("(")
    name = name.strip()
    if "[" in postgres:
        return "VARCHAR"
    if name.startswith("timestamp"):
        return "TIMESTAMP"
    if name == "time" or name.startswith("time "):
        return "TIME"
    base = _TYPES.get(name, "VARCHAR")
    # Only a numeric size is copied into the SQLite DDL: the script is untrusted text.
    sized = base in {"CHAR", "VARCHAR", "NUMERIC"} and re.fullmatch(r"\d+(?:, ?\d+)?\)", size)
    return f"{base}({size}" if sized else base


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def copy_fields(line: str) -> list[str | None]:
    """One line of PostgreSQL's `COPY` text format: tab-separated, `\\N` for null, and
    backslash escapes."""
    return [
        None if f == "\\N" else _ESCAPE.sub(_unescape, f) if "\\" in f else f
        for f in line.removesuffix("\n").split("\t")
    ]


def _unescape(match: re.Match[str]) -> str:
    octal, hexadecimal, other = match.groups()
    if octal:
        return chr(int(octal, 8))
    if hexadecimal:
        return chr(int(hexadecimal, 16))
    return _ESCAPED.get(other, other)


def _data_file(member: str) -> str | None:
    folder, _, name = member.partition("/")
    return name if folder == "mbdump" and name and "/" not in name else None


def _members(archive: Path) -> Iterator[tuple[tarfile.TarFile, tarfile.TarInfo]]:
    """The archive's regular files, in order. Refuses an archive past `MAX_UNPACKED` bytes."""
    total = 0
    with tarfile.open(archive, "r|xz") as tar:
        for member in tar:
            total += member.size
            if total > MAX_UNPACKED:
                raise BenchmarkError("Refusing an archive that unpacks past the size cap.")
            if member.type in (tarfile.REGTYPE, tarfile.AREGTYPE):
                yield tar, member


def read_index(archive: Path) -> tuple[set[str], dict[str, str]]:
    """The names of the archive's data files, and its `METADATA` files' text."""
    data, metadata = set(), {}
    for tar, member in _members(archive):
        if name := _data_file(member.name):
            data.add(name)
        elif (base := member.name.rsplit("/", 1)[-1]) in METADATA:
            handle = tar.extractfile(member)
            assert handle is not None
            metadata[base] = handle.read(200).decode("utf-8").strip()
    return data, metadata


def build_sqlite(tables: dict[str, Table], archive: Path, target: Path) -> tuple[int, int]:
    """Writes the tables with a data file in `archive` to a new SQLite file, with their declared
    Keys, and their declared Relationships to each other. Returns the tables and rows written."""
    present, _ = read_index(archive)
    kept = {name: table for name, table in tables.items() if name in present}
    if not kept:
        raise BenchmarkError("The archive has no data file for any table of the schema.")
    rows = 0
    connection = sqlite3.connect(target)
    try:
        connection.execute("PRAGMA journal_mode = OFF")
        connection.execute("PRAGMA synchronous = OFF")
        for name, table in kept.items():
            _execute(connection, _create(name, table, kept))
        for tar, member in _members(archive):
            data = _data_file(member.name)
            if data in kept:
                handle = tar.extractfile(member)
                assert data is not None
                assert handle is not None
                rows += _load(connection, data, kept[data], handle)
        uniques = [(n, u) for n, t in kept.items() for u in t.uniques]
        for index, (name, columns) in enumerate(uniques):
            _execute(
                connection,
                f"CREATE UNIQUE INDEX {_quote(f'holdout_unique_{index}')} ON {_quote(name)} "
                f"({', '.join(_quote(c) for c in columns)})",
            )
        connection.commit()
    finally:
        connection.close()
    return len(kept), rows


def _create(name: str, table: Table, kept: dict[str, Table]) -> str:
    parts = [f"{_quote(c)} {kind}" for c, kind in table.columns]
    if table.primary_key:
        parts.append(f"PRIMARY KEY ({', '.join(_quote(c) for c in table.primary_key)})")
    parts += [
        f"FOREIGN KEY ({', '.join(_quote(c) for c in mine)}) REFERENCES {_quote(parent)} "
        f"({', '.join(_quote(c) for c in theirs)})"
        for mine, parent, theirs in table.foreign_keys
        if parent in kept
    ]
    return f"CREATE TABLE {_quote(name)} ({', '.join(parts)})"


def _load(connection: sqlite3.Connection, name: str, table: Table, handle: IO[bytes]) -> int:
    width = len(table.columns)
    booleans = [i for i, (_, kind) in enumerate(table.columns) if kind == "BOOLEAN"]
    mismatched = 0

    def rows() -> Iterator[list[str | int | None]]:
        nonlocal mismatched
        for line in iter(lambda: handle.readline(MAX_LINE), b""):
            if len(line) == MAX_LINE and not line.endswith(b"\n"):
                raise BenchmarkError("Refusing a row longer than the line cap.")
            fields: list[str | int | None] = list(copy_fields(line.decode("utf-8")))
            if len(fields) != width:
                mismatched += 1
                continue
            for i in booleans:
                fields[i] = {"t": 1, "f": 0}.get(str(fields[i]), fields[i])
            yield fields

    placeholders = ", ".join("?" * width)
    insert = f"INSERT INTO {_quote(name)} VALUES ({placeholders})"  # noqa: S608 - quoted name
    count = _execute(connection, insert, rows())
    if mismatched:
        raise BenchmarkError(f"{mismatched} rows do not match their table's columns.")
    return count


def _execute(
    connection: sqlite3.Connection, sql: str, rows: Iterable[list[str | int | None]] | None = None
) -> int:
    """Runs `sql`, raising an error that names no table or column: SQLite's own messages do."""
    try:
        cursor = connection.execute(sql) if rows is None else connection.executemany(sql, rows)
    except sqlite3.Error as error:
        raise BenchmarkError(f"SQLite refused the holdout: {type(error).__name__}.") from None
    return cursor.rowcount
