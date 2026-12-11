"""A small Northwind-like Catalog, for tests that need no Schema Archaeologist."""

import pytest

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
