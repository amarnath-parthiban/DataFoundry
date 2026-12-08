"""Which services ContractBreaker may send requests to (ticket 310).

Only loopback: the shipped sample service, or a localhost service the user names behind an
explicit flag. The check is made on the resolved addresses, and the URL handed to the engine
names the address itself, so a second lookup (DNS rebinding) cannot reach another host.
"""

from collections.abc import Sequence
from ipaddress import ip_address
from urllib.parse import urlsplit, urlunsplit


class TargetError(ValueError):
    """The target is not allowed."""


def pinned_loopback(url: str, addresses: Sequence[str]) -> str:
    """`url` with its host replaced by its first resolved address, if every address it
    resolves to is loopback; otherwise TargetError."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise TargetError(f"Not an http(s) URL: {url!r}")
    if not addresses:
        raise TargetError(f"{parts.hostname!r} does not resolve.")
    outside = [address for address in addresses if not ip_address(address).is_loopback]
    if outside:
        raise TargetError(
            f"{parts.hostname!r} resolves to {', '.join(outside)}, which is not loopback; "
            "only a service on this machine may be tested."
        )
    address = ip_address(addresses[0])
    host = f"[{address}]" if address.version == 6 else str(address)
    netloc = host if parts.port is None else f"{host}:{parts.port}"
    # shortcut: an https target's certificate is then checked against the address, not its
    # name; keep the name and pin the address in the HTTP client if https on localhost is needed.
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
