"""The DAG `record.py` runs in a local Airflow (roadmap item S4.1). Plain Airflow: Python tasks
with declared inlets and outlets, no statistics sent, and nothing here knows of any fault."""

import csv
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from airflow.providers.standard.sensors.filesystem import FileSensor
from airflow.sdk import DAG, Asset, task

SHOP = Path("/tmp/shop")  # noqa: S108 - neutral: paths end up in the recorded events
LANDING = {
    name: Asset(f"file://{SHOP}/landing/{name}") for name in ("customers", "products", "orders")
}
STAGING = {name: Asset(f"file://{SHOP}/staging/{name}") for name in LANDING}
SALES = Asset(f"file://{SHOP}/marts/sales")
REPORT = Asset(f"file://{SHOP}/reports/revenue")


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, strict=True))


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _ingest(name: str, key: str, run_id: str | None) -> None:
    rows = _read(SHOP / str(run_id) / "landing" / f"{name}.csv")
    _write(
        SHOP / str(run_id) / "staging" / f"{name}.csv",
        [{**row, key: int(row[key])} for row in rows],
    )


with DAG(
    "daily_sales",
    schedule=None,
    start_date=datetime(2026, 1, 1),
    max_active_runs=4,
    default_args={"owner": "shop"},
):
    wait_for_orders = FileSensor(
        task_id="wait_for_orders",
        filepath=f"{SHOP}/{{{{ run_id }}}}/landing/orders.csv",
        poke_interval=5,
        timeout=7200,
    )

    @task(inlets=[LANDING["customers"]], outlets=[STAGING["customers"]])
    def ingest_customers(run_id: str | None = None) -> None:
        _ingest("customers", "customer_id", run_id)

    @task(inlets=[LANDING["products"]], outlets=[STAGING["products"]])
    def ingest_products(run_id: str | None = None) -> None:
        _ingest("products", "product_id", run_id)

    @task(inlets=[LANDING["orders"]], outlets=[STAGING["orders"]])
    def ingest_orders(run_id: str | None = None) -> None:
        _ingest("orders", "order_id", run_id)

    @task(inlets=list(STAGING.values()), outlets=[SALES])
    def join_sales(run_id: str | None = None) -> None:
        staging = SHOP / str(run_id) / "staging"
        customers = {row["customer_id"]: row for row in _read(staging / "customers.csv")}
        products = {row["product_id"]: row for row in _read(staging / "products.csv")}
        sales = [
            {
                "order_id": order["order_id"],
                # A left join: an order whose customer is missing is kept, as many real ones do.
                "country": customers.get(order["customer_id"], {}).get("country") or "unknown",
                "revenue": int(order["quantity"]) * float(products[order["product_id"]]["price"]),
            }
            for order in _read(staging / "orders.csv")
        ]
        _write(SHOP / str(run_id) / "marts" / "sales.csv", sales)

    @task(inlets=[SALES], outlets=[REPORT])
    def build_revenue_report(run_id: str | None = None) -> None:
        revenue: Counter[str] = Counter()
        for row in _read(SHOP / str(run_id) / "marts" / "sales.csv"):
            revenue[row["country"]] += float(row["revenue"])  # type: ignore[assignment]
        _write(
            SHOP / str(run_id) / "reports" / "revenue.csv",
            [
                {"country": country, "revenue": round(total, 2)}
                for country, total in revenue.items()
            ],
        )

    orders = ingest_orders()
    wait_for_orders >> orders
    [ingest_customers(), ingest_products(), orders] >> join_sales() >> build_revenue_report()
