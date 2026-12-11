"""A small Northwind-like Catalog, for tests that need no Schema Archaeologist."""

from pathlib import Path

import duckdb
import pytest

from intent_compiler.runtime.outcome import Source
from intent_compiler.validation.catalog import ColumnInfo, Family, SourceInfo, TableInfo


def _columns(*specs: tuple[str, str, Family, bool]) -> tuple[ColumnInfo, ...]:
    return tuple(
        ColumnInfo(name=name, data_type=data_type, family=family, nullable=nullable)
        for name, data_type, family, nullable in specs
    )


ORDERS = TableInfo(
    qualified_name="public.orders",
    columns=_columns(
        ("order_id", "smallint", "integer", False),
        ("customer_id", "character varying", "text", True),
        ("order_date", "date", "temporal", True),
        ("required_date", "date", "temporal", True),
        ("shipped_date", "date", "temporal", True),
        ("freight", "real", "float", True),
        ("ship_country", "character varying", "text", True),
    ),
    keys=(("order_id",),),
    findings=("ship_region is empty in 61% of rows.",),
)
CUSTOMERS = TableInfo(
    qualified_name="public.customers",
    columns=_columns(
        ("customer_id", "character varying", "text", False),
        ("company_name", "character varying", "text", False),
        ("country", "character varying", "text", True),
    ),
    keys=(("customer_id",),),
)
ORDER_DETAILS = TableInfo(
    qualified_name="public.order_details",
    columns=_columns(
        ("order_id", "smallint", "integer", False),
        ("product_id", "smallint", "integer", False),
        ("unit_price", "real", "float", False),
        ("quantity", "smallint", "integer", False),
        ("discount", "numeric(4,2)", "decimal", False),
    ),
    keys=(("order_id", "product_id"),),
)
NORTHWIND = SourceInfo(
    name="northwind",
    kind="postgresql",
    snapshot_id="11111111-1111-1111-1111-111111111111",
    tables=(ORDERS, CUSTOMERS, ORDER_DETAILS),
)


class FixedCatalog:
    def __init__(self, *sources: SourceInfo) -> None:
        self._sources = {source.name: source for source in sources}

    def source(self, name: str) -> SourceInfo | None:
        return self._sources.get(name)


@pytest.fixture
def catalog() -> FixedCatalog:
    return FixedCatalog(NORTHWIND)


# The catalog's tables as a DuckDB file, so the runner needs no server and no extension.
_ROWS = """
CREATE SCHEMA public;
CREATE TABLE public.orders (
    order_id SMALLINT NOT NULL, customer_id VARCHAR, order_date DATE, required_date DATE,
    shipped_date DATE, freight REAL, ship_country VARCHAR);
INSERT INTO public.orders VALUES
    (1, 'ALFKI', '1997-01-01', '1997-01-10', '1997-01-12', 10.5, 'Germany'),
    (2, 'ALFKI', '1997-02-01', '1997-02-10', '1997-02-05', 20.0, 'Germany'),
    (3, 'BONAP', '1997-03-01', '1997-03-10', '1997-03-15', 5.25, 'France'),
    (4, 'BONAP', '1997-04-01', '1997-04-10', NULL, NULL, 'France'),
    (5, 'CHOPS', '1997-05-01', '1997-05-10', '1997-05-20', 30.0, 'Switzerland'),
    (6, NULL, '1997-06-01', '1997-06-10', '1997-06-11', 1.0, 'France');
CREATE TABLE public.customers (
    customer_id VARCHAR NOT NULL, company_name VARCHAR NOT NULL, country VARCHAR);
INSERT INTO public.customers VALUES
    ('ALFKI', 'Alfreds Futterkiste', 'Germany'),
    ('BONAP', 'Bon app''', 'France'),
    ('CHOPS', 'Chop-suey Chinese', 'Switzerland');
CREATE TABLE public.order_details (
    order_id SMALLINT NOT NULL, product_id SMALLINT NOT NULL, unit_price REAL NOT NULL,
    quantity SMALLINT NOT NULL, discount DECIMAL(4, 2) NOT NULL);
INSERT INTO public.order_details VALUES
    (1, 11, 14.0, 12, 0.00), (1, 42, 9.8, 10, 0.00), (3, 72, 34.8, 5, 0.15),
    (5, 11, 14.0, 9, 0.05), (6, 42, 9.8, 40, 0.25);
"""


@pytest.fixture
def northwind_file(tmp_path: Path) -> Path:
    path = tmp_path / "northwind.duckdb"
    with duckdb.connect(str(path)) as connection:
        connection.execute(_ROWS)
    return path


class FakeSources(FixedCatalog):
    """The catalog and the DuckDB file, with the current structure the snapshot's unless changed."""

    def __init__(self, source: SourceInfo, database: Path) -> None:
        super().__init__(source)
        self.database = database
        self.current = {t.qualified_name: t.structure_hash() for t in source.tables}

    def connection(self, name: str, password: str | None) -> Source:
        return Source(kind="duckdb", url=f"duckdb:///{self.database.as_posix()}", password=None)

    def current_structure(self, name: str, password: str | None) -> dict[str, str]:
        return dict(self.current)


@pytest.fixture
def sources(northwind_file: Path) -> FakeSources:
    return FakeSources(NORTHWIND, northwind_file)


@pytest.fixture
def changed_sources(northwind_file: Path) -> FakeSources:
    """As `sources`, but `public.orders` has changed since the snapshot."""
    changed = FakeSources(NORTHWIND, northwind_file)
    changed.current["public.orders"] = "0" * 64
    return changed
