"""Errors a user can act on. Their messages are safe to print and log: no URLs, no values."""


class CatalogError(Exception):
    """A request the catalog refuses, such as a duplicate source name or an unknown snapshot."""


class ProductionSourceError(CatalogError):
    """The DataSource is marked production, so no module opens it."""

    def __init__(self, name: str) -> None:
        super().__init__(
            f"Source {name!r} is marked production, so no module reads it. Register a"
            " non-production copy, or clear the mark with"
            f" `datafoundry source mark {name} --not-production`."
        )
