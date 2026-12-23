from datetime import UTC, datetime
from uuid import uuid4

import pytest

from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.sources import DataSource, SourceKind, new_data_source


def _new(
    name: str = "pagila",
    url: str = "sqlite:///x.db",
    env: str | None = None,
    allow_remote: bool = False,
) -> DataSource:
    return new_data_source(
        id=uuid4(),
        name=name,
        url=url,
        password_env=env,
        added_at=datetime.now(UTC),
        allow_remote=allow_remote,
    )


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("postgresql://reader@127.0.0.1:5432/pagila", SourceKind.POSTGRESQL),
        ("postgresql+psycopg://reader@127.0.0.1/pagila", SourceKind.POSTGRESQL),
        ("sqlite:///C:/data/chinook.db", SourceKind.SQLITE),
        ("mysql://reader@127.0.0.1:3306/shop", SourceKind.MYSQL),
        ("mysql+pymysql://reader@localhost/shop", SourceKind.MYSQL),
        ("mysql://reader@[::1]/shop", SourceKind.MYSQL),
        ("mysql:///shop", SourceKind.MYSQL),  # no host: 127.0.0.1
        ("mariadb://reader@127.0.0.1/shop", SourceKind.MYSQL),
        ("duckdb:///C:/data/shop.duckdb", SourceKind.DUCKDB),
        ("files:///C:/data/shop", SourceKind.FILES),
    ],
)
def test_supported_urls_are_accepted(url: str, kind: SourceKind) -> None:
    assert _new(url=url).kind is kind


@pytest.mark.parametrize(
    "url",
    [
        "mysql://reader@db.example/shop",
        "mysql+pymysql://reader@192.0.2.1:3306/shop",
        "mariadb://reader@[2001:db8::1]/shop",
        "mariadb://127.0.0.1@db.example/shop",  # the user name is not the host
        "mysql://reader@localhost.db.example/shop",
    ],
)
def test_a_remote_mysql_server_needs_the_flag(url: str) -> None:
    with pytest.raises(CatalogError, match="--allow-remote") as error:
        _new(url=url)
    assert "db.example" not in str(error.value)

    assert _new(url=url, allow_remote=True).url == url


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://reader:s3cret@127.0.0.1/pagila",
        "postgresql://reader:@127.0.0.1/pagila",
        "postgresql://reader@127.0.0.1/pagila?password=s3cret",
        "mysql://reader:s3cret@127.0.0.1/shop",
        "mariadb://reader:@127.0.0.1/shop",
        "mysql://reader@127.0.0.1/shop?password=s3cret",
    ],
)
def test_urls_with_a_password_are_rejected_without_echoing_it(url: str) -> None:
    with pytest.raises(CatalogError, match="contains a password") as error:
        _new(url=url)
    assert "s3cret" not in str(error.value)


@pytest.mark.parametrize(
    ("url", "name", "env", "message"),
    [
        ("oracle://h/db", "x", None, "Only postgresql"),
        ("sqlite://", "x", None, "file path"),
        ("sqlite:///:memory:", "x", None, "file path"),
        ("duckdb:///:memory:", "x", None, "file path"),
        ("files://", "x", None, "file path"),
        ("sqlite:///x.db", "x", "PW", "no password"),
        ("duckdb:///x.duckdb", "x", "PW", "no password"),
        ("files:///data", "x", "PW", "no password"),
        ("mysql://reader@h", "x", "PW", "names its database"),
        ("mariadb://reader@h/", "x", "PW", "names its database"),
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
