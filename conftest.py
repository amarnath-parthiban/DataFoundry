"""Shared pytest setup: Hypothesis profiles, and app state that is never the real one."""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import settings
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

settings.register_profile("dev", max_examples=100)
settings.register_profile("ci", max_examples=500, print_blob=True)
settings.load_profile("ci" if os.environ.get("CI") else "dev")


@pytest.fixture(scope="session", autouse=True)
def _never_the_real_app_state(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """No test, and no command that a test starts, may open the developer's own app state: not
    the file in the application data folder, nor the PostgreSQL named in their shell."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATAFOUNDRY_STATE_DIR", str(tmp_path_factory.mktemp("app-state")))
        patch.delenv("DATAFOUNDRY_DATABASE_URL", raising=False)
        yield


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """The repository root. mutmut runs a copy of a module's tests from `mutants/`, so counting
    parents from a test file is off by one there; this file is never copied."""
    return Path(__file__).parent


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
