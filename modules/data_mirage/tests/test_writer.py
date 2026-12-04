"""PostgreSQL output refuses a password in its URL and the source's database, before it
connects to anything."""

import pytest

from data_mirage.domain.generation import GenerationError
from data_mirage.domain.model import SourceRef
from data_mirage.infrastructure.writer import PostgresDatasetWriter

SOURCE = SourceRef(
    name="pagila",
    kind="postgresql",
    url="postgresql+psycopg://reader@127.0.0.1:5432/pagila",
    password_env="PAGILA_PASSWORD",  # noqa: S106 (a variable name)
)


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ("postgresql://reader:secret@127.0.0.1/copy", "contains a password"),
        ("postgresql://reader@127.0.0.1/copy?password=secret", "contains a password"),
        ("postgresql://reader@127.0.0.1", "names no database"),
        ("postgresql://writer@127.0.0.1/pagila", "never writes into its source"),
        ("secret is not a URL", "not a database URL"),
    ],
)
def test_postgresql_output_is_refused(target: str, message: str) -> None:
    with pytest.raises(GenerationError, match=message) as refused:
        PostgresDatasetWriter().check(target, SOURCE)
    assert "secret" not in str(refused.value)
