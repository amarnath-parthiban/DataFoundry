"""DataSource registration rules. A DataSource never stores a password."""

import re
from datetime import datetime
from enum import StrEnum
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from schema_archaeologist.domain.errors import CatalogError

# The single default Workspace (GLOSSARY.md); the initial migration seeds a row with this ID.
DEFAULT_WORKSPACE_ID = UUID("6d1c2f0e-6f7a-4c39-9b8e-5a3e0f1d2c4b")

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")
_ENV_VAR = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class SourceKind(StrEnum):
    POSTGRESQL = "postgresql"
    SQLITE = "sqlite"


class DataSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    workspace_id: UUID
    name: str
    kind: SourceKind
    url: str
    password_env: str | None
    added_at: datetime


def new_data_source(
    *, id: UUID, name: str, url: str, password_env: str | None, added_at: datetime
) -> DataSource:
    """Validate a registration. Error messages never echo the URL."""
    if not _NAME.fullmatch(name):
        raise CatalogError(
            "A source name is 1-63 letters, digits, '_', '.' or '-',"
            " starting with a letter or digit."
        )
    if password_env is not None and not _ENV_VAR.fullmatch(password_env):
        raise CatalogError("The password variable must be a valid environment variable name.")

    parts = urlsplit(url)
    dialect = parts.scheme.partition("+")[0]
    try:
        kind = SourceKind(dialect)
    except ValueError:
        raise CatalogError("Only postgresql:// and sqlite:// URLs are supported.") from None
    if parts.password is not None or "password" in parse_qs(parts.query):
        raise CatalogError(
            "The URL contains a password. Remove it and pass --password-env with the name "
            "of an environment variable that holds it."
        )
    if kind is SourceKind.SQLITE:
        if parts.path in ("", "/", "/:memory:"):
            raise CatalogError("A SQLite URL needs a file path, such as sqlite:///chinook.db.")
        if password_env is not None:
            raise CatalogError("A SQLite source takes no password.")

    return DataSource(
        id=id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        name=name,
        kind=kind,
        url=url,
        password_env=password_env,
        added_at=added_at,
    )
