from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"


@pytest.mark.postgres
def test_migrations_apply_and_match_table_definitions(postgres_url: str) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))

    command.upgrade(config, "head")
    command.check(config)  # raises if the table definitions drift from the migrations
