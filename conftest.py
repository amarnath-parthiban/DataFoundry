"""Shared pytest setup: Hypothesis profiles and the throwaway PostgreSQL database."""

import os
import uuid
from collections.abc import Iterator

import pytest
from hypothesis import settings
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

settings.register_profile("dev", max_examples=100)
settings.register_profile("ci", max_examples=500, print_blob=True)
settings.load_profile("ci" if os.environ.get("CI") else "dev")


@pytest.fixture(scope="session", autouse=True)
def _prior_model() -> Iterator[None]:
    """Tests of the pipeline score with the hand-set prior, so they do not move each time a
    release retrains the shipped model. Tests of the shipped model load its file by path."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            "schema_archaeologist.infrastructure.models.DEFAULT_MODEL", "sa-prior-0.1.0.dev0.json"
        )
        yield


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """URL of a fresh database, created for this session and dropped afterwards."""
    server_url = os.environ.get("DATAFOUNDRY_TEST_DATABASE_URL")
    if not server_url:
        if os.environ.get("CI"):
            pytest.fail("DATAFOUNDRY_TEST_DATABASE_URL must be set in CI.")
        pytest.skip("DATAFOUNDRY_TEST_DATABASE_URL is not set.")

    name = f"datafoundry_test_{uuid.uuid4().hex}"
    admin = create_engine(server_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield make_url(server_url).set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()
