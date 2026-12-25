"""DataSource registration rules. A DataSource never stores a password."""

import re
from datetime import datetime
from enum import StrEnum
from ipaddress import ip_address
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from schema_archaeologist.domain.errors import CatalogError

# The single default Workspace (GLOSSARY.md); the initial migration seeds a row with this ID.
DEFAULT_WORKSPACE_ID = UUID("6d1c2f0e-6f7a-4c39-9b8e-5a3e0f1d2c4b")

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")
_ENV_VAR = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def is_source_name(text: str) -> bool:
    return _NAME.fullmatch(text) is not None


class SourceKind(StrEnum):
    POSTGRESQL = "postgresql"
    SQLITE = "sqlite"
    MYSQL = "mysql"  # MySQL and MariaDB
    DUCKDB = "duckdb"
    FILES = "files"  # a folder of Parquet and CSV files, one data asset per file


# Kinds read from a local file or folder: they need a path and take no password.
_LOCAL = {SourceKind.SQLITE, SourceKind.DUCKDB, SourceKind.FILES}


class DataSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    workspace_id: UUID
    name: str
    kind: SourceKind
    url: str
    password_env: str | None
    added_at: datetime
    # No module opens a source marked production (issue #185).
    production: bool = False


def new_data_source(
    *,
    id: UUID,
    name: str,
    url: str,
    password_env: str | None,
    added_at: datetime,
    allow_remote: bool = False,
    production: bool = False,
) -> DataSource:
    """Validate a registration. Error messages never echo the URL. A MySQL or MariaDB server
    on another machine needs `allow_remote`, since its certificate is not verified."""
    if not is_source_name(name):
        raise CatalogError(
            "A source name is 1-63 letters, digits, '_', '.' or '-',"
            " starting with a letter or digit."
        )
    if password_env is not None and not _ENV_VAR.fullmatch(password_env):
        raise CatalogError("The password variable must be a valid environment variable name.")

    parts = urlsplit(url)
    dialect = parts.scheme.partition("+")[0]
    try:
        kind = SourceKind("mysql" if dialect == "mariadb" else dialect)
    except ValueError:
        raise CatalogError(
            "Only postgresql://, mysql://, mariadb://, sqlite://, duckdb:// and files:// URLs "
            "are supported."
        ) from None
    if parts.password is not None or "password" in parse_qs(parts.query):
        raise CatalogError(
            "The URL contains a password. Remove it and pass --password-env with the name "
            "of an environment variable that holds it."
        )
    if kind in _LOCAL:
        if parts.path in ("", "/", "/:memory:"):
            raise CatalogError(
                "This URL needs a file path, such as sqlite:///chinook.db, "
                "duckdb:///shop.duckdb or files:///data/shop (a folder)."
            )
        if password_env is not None:
            raise CatalogError(f"A {kind} source takes no password.")
    if kind is SourceKind.MYSQL:
        if parts.path.strip("/") == "":
            raise CatalogError("A MySQL URL names its database, such as mysql://reader@host/shop.")
        if not allow_remote and not _is_this_machine(parts.hostname):
            raise CatalogError(
                "A MySQL or MariaDB server on another machine needs --allow-remote: its "
                "certificate is not verified, and the password and values cross the network "
                "unencrypted if it offers no TLS."
            )

    return DataSource(
        id=id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        name=name,
        kind=kind,
        url=url,
        password_env=password_env,
        added_at=added_at,
        production=production,
    )


def _is_this_machine(host: str | None) -> bool:
    """No host, `localhost` or a loopback address. Any other name is not looked up: what it
    resolves to can change after the registration."""
    if host is None or host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False
