from datetime import UTC, datetime
from uuid import uuid4

import pytest

from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.sources import DataSource, SourceKind, new_data_source


def _new(name: str = "pagila", url: str = "sqlite:///x.db", env: str | None = None) -> DataSource:
    return new_data_source(
        id=uuid4(), name=name, url=url, password_env=env, added_at=datetime.now(UTC)
    )


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("postgresql://reader@127.0.0.1:5432/pagila", SourceKind.POSTGRESQL),
        ("postgresql+psycopg://reader@127.0.0.1/pagila", SourceKind.POSTGRESQL),
        ("sqlite:///C:/data/chinook.db", SourceKind.SQLITE),
    ],
)
def test_supported_urls_are_accepted(url: str, kind: SourceKind) -> None:
    assert _new(url=url).kind is kind


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://reader:s3cret@127.0.0.1/pagila",
        "postgresql://reader:@127.0.0.1/pagila",
        "postgresql://reader@127.0.0.1/pagila?password=s3cret",
    ],
)
def test_urls_with_a_password_are_rejected_without_echoing_it(url: str) -> None:
    with pytest.raises(CatalogError, match="contains a password") as error:
        _new(url=url)
    assert "s3cret" not in str(error.value)


@pytest.mark.parametrize(
    ("url", "name", "env", "message"),
    [
        ("mysql://h/db", "x", None, "Only postgresql"),
        ("sqlite://", "x", None, "file path"),
        ("sqlite:///:memory:", "x", None, "file path"),
        ("sqlite:///x.db", "x", "PW", "no password"),
        ("sqlite:///x.db", "-bad", None, "source name"),
        ("sqlite:///x.db", "", None, "source name"),
        ("postgresql://h/db", "x", "not a var", "environment variable"),
    ],
)
def test_invalid_registrations_are_rejected(
    url: str, name: str, env: str | None, message: str
) -> None:
    with pytest.raises(CatalogError, match=message):
        _new(name=name, url=url, env=env)
