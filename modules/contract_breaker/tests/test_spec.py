"""Reading the Contract: a file, or a loopback URL that may not redirect (ticket 310)."""

import json
from pathlib import Path

import pytest
from starlette.types import Receive, Scope, Send

from contract_breaker.evaluation.sample_service import SPEC_PATH, create_app, serve
from contract_breaker.infrastructure.spec import SpecError, read_spec


def test_a_file_and_the_served_document_read_the_same() -> None:
    with serve(create_app(frozenset())) as url:
        served = read_spec(f"{url}/openapi.json")

    assert json.loads(served) == json.loads(SPEC_PATH.read_text(encoding="utf-8"))


async def _redirect(scope: Scope, receive: Receive, send: Send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 302,
            "headers": [(b"location", b"http://example.com/openapi.json")],
        }
    )
    await send({"type": "http.response.body", "body": b""})


def test_a_redirect_is_not_followed() -> None:
    with serve(_redirect) as url, pytest.raises(SpecError, match="302"):
        read_spec(f"{url}/openapi.json")


def test_a_missing_or_binary_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(SpecError, match="Cannot read"):
        read_spec(str(tmp_path / "missing.json"))
    (tmp_path / "binary").write_bytes(b"\xff\xfe")
    with pytest.raises(SpecError, match="UTF-8"):
        read_spec(str(tmp_path / "binary"))
