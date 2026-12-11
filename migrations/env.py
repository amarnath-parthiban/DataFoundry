"""Alembic environment for the DataFoundry app database.

Collects every module's metadata through its public `api`. Besides `apps/cli`, this is the
only place that reads configuration (`DATAFOUNDRY_DATABASE_URL`).
"""

import os

from alembic import context
from sqlalchemy import create_engine, pool

from contract_breaker import api as contract_breaker
from data_mirage import api as data_mirage
from intent_compiler import api as intent_compiler
from pipeline_autopsy import api as pipeline_autopsy
from schema_archaeologist import api as schema_archaeologist

target_metadata = [
    schema_archaeologist.metadata,
    data_mirage.metadata,
    pipeline_autopsy.metadata,
    contract_breaker.metadata,
    intent_compiler.metadata,
]

url = context.config.get_main_option("sqlalchemy.url") or os.environ.get("DATAFOUNDRY_DATABASE_URL")
if not url:
    raise SystemExit("Set DATAFOUNDRY_DATABASE_URL to the app database URL.")

if context.is_offline_mode():
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
