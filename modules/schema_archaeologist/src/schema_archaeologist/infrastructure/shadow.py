"""Try an export's DDL on a shadow database: an empty scratch database the user names (rule 9).

The snapshot's tables are restored with no data, the DDL is applied, and everything is rolled
back. A database that holds any table is refused, so a source or the app database never is.
"""

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.export import Export, shadow_statements, sql_statements
from schema_archaeologist.domain.sources import SourceKind


def validate_on_shadow(url: str, export: Export) -> tuple[str, str] | None:
    """The first statement that fails and the database's error, or None if all apply."""
    sqlite = export.dialect is SourceKind.SQLITE
    parsed = make_url(url)
    # The URL comes from the command line, so it never holds a password; error messages never
    # echo it.
    if parsed.password is not None:
        raise CatalogError("The shadow URL contains a password. Set PGPASSWORD instead.")
    if parsed.get_backend_name() != export.dialect.value:
        raise CatalogError(f"The shadow database must be {export.dialect.value}, like the source.")
    statements = shadow_statements(export) + sql_statements(export)  # refuses other dialects
    # Python's sqlite3 commits before DDL unless autocommit is off; then DDL rolls back too.
    engine = create_engine(url, connect_args={"autocommit": False} if sqlite else {})
    try:
        with engine.connect() as connection, connection.begin() as transaction:
            inspector = inspect(connection)
            for schema in inspector.get_schema_names():
                if schema != "information_schema" and (
                    inspector.get_table_names(schema) or inspector.get_view_names(schema)
                ):
                    raise CatalogError(
                        "The shadow database is not empty. Name an empty scratch database."
                    )
            failure = None
            for statement in statements:
                try:
                    connection.exec_driver_sql(statement)
                except DBAPIError as error:
                    failure = statement, str(error.orig)
                    break
            transaction.rollback()
    finally:
        engine.dispose()
    return failure
