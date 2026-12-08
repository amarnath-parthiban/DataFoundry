"""Read the OpenAPI document a run tests, so its text can be stored as the Contract."""

import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

MAX_SPEC_BYTES = 10 * 1024 * 1024


class SpecError(ValueError):
    """The spec could not be read."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # a 3xx then raises, as ticket 310 allows no redirect


def read_spec(location: str) -> str:
    """The OpenAPI text at `location`: a file, or a URL the caller has pinned to loopback."""
    try:
        if urlsplit(location).scheme in ("http", "https"):
            # No proxy: one from the environment would carry the request off this machine.
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
            with opener.open(location, timeout=30) as response:
                raw: bytes = response.read(MAX_SPEC_BYTES + 1)
        else:
            raw = Path(location).read_bytes()
    except OSError as error:  # URLError and HTTPError included
        raise SpecError(f"Cannot read the spec at {location}: {error}") from error
    if len(raw) > MAX_SPEC_BYTES:
        raise SpecError(f"The spec at {location} is over {MAX_SPEC_BYTES} bytes.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SpecError(f"The spec at {location} is not UTF-8 text.") from error
