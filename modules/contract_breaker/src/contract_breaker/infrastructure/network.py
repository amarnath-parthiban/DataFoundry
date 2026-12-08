"""Name resolution for the target check (ticket 310)."""

import socket


def resolve(host: str) -> list[str]:
    """Every address `host` resolves to, in the resolver's order; none if it does not."""
    try:
        found = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return []
    return list(dict.fromkeys(str(entry[4][0]) for entry in found))
