import pytest

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.simulator import Injection, run_pipeline
from pipeline_autopsy.ingestion.openlineage import RunEvent


def small_chinook() -> api.Chinook:
    """A few rows in Chinook's shape, so tests need no download."""
    customers = [(i, ("Brazil", "Canada", "France")[i % 3], None, 3) for i in range(1, 10)]
    tracks = [
        (i, i % 4 + 1, f"Composer {i}" if i % 3 else None, 200_000 + i, 0.99) for i in range(1, 31)
    ]
    invoices = [(i, i % 9 + 1, f"2025-01-{i % 28 + 1:02d} 00:00:00", 3.96) for i in range(1, 61)]
    lines = [(i, (i - 1) // 4 + 1, (i * 7) % 30 + 1, 0.99, 1) for i in range(1, 241)]
    return api.Chinook(
        {
            "customers": (("CustomerId", "Country", "Company", "SupportRepId"), customers),
            "tracks": (("TrackId", "GenreId", "Composer", "Milliseconds", "UnitPrice"), tracks),
            "invoices": (("InvoiceId", "CustomerId", "InvoiceDate", "Total"), invoices),
            "invoice_lines": (
                ("InvoiceLineId", "InvoiceId", "TrackId", "UnitPrice", "Quantity"),
                lines,
            ),
        }
    )


@pytest.fixture
def chinook() -> api.Chinook:
    return small_chinook()


@pytest.fixture(scope="session")
def healthy() -> list[api.WorkflowRun]:
    """The small pipeline's seven healthy runs, days 1 to 7 of seed 0."""
    data = small_chinook()
    return [api.reconstruct(tuple(run_pipeline(data, day=day, seed=0))) for day in range(1, 8)]


@pytest.fixture(scope="session")
def checked() -> dict[str, list[RunEvent]]:
    """Day 8 with the check step: healthy, and with broken references in invoice_lines."""
    data = small_chinook()
    broken = Injection("broken_references", "job:ingest_invoice_lines", 0.75, seed=0)
    return {
        "healthy": run_pipeline(data, day=8, seed=0, check_step=True),
        "broken": run_pipeline(data, day=8, seed=0, injection=broken, check_step=True),
    }
