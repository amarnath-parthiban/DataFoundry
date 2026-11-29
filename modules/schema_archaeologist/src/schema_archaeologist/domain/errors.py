"""Errors a user can act on. Their messages are safe to print and log: no URLs, no values."""


class CatalogError(Exception):
    """A request the catalog refuses, such as a duplicate source name or an unknown snapshot."""
