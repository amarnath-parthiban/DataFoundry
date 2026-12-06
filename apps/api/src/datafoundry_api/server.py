"""The HTTP API: the modules' use cases as JSON, for one person on this machine.

Ticket 019 and ADR 0015. It listens on 127.0.0.1 only and has no authentication, so every
request must come from a loopback address with a local Host header, and a Verdict post must
carry the per-process CSRF token. There is no CORS: other origins cannot read a response.
"""

import getpass
import ipaddress
import secrets
import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from data_mirage import api as mirage
from datafoundry_api import rows
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api

HOST = "127.0.0.1"
# The names a page served from this machine sends as its Host. Any other name is a page whose
# DNS name was pointed at 127.0.0.1 (DNS rebinding), and would otherwise count as same-origin.
_LOCAL_NAMES = frozenset({"127.0.0.1", "localhost"})


class VerdictPost(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: uuid.UUID
    decision: api.Decision
    note: str | None = Field(default=None, max_length=2000)
    decided_by: str | None = Field(default=None, min_length=1, max_length=200)


def create_app(
    adapters: api.Adapters, datasets: mirage.DatasetRepository, store: autopsy.Store
) -> FastAPI:
    """The API over the given app state. Only the CLI reads configuration, so it passes them."""
    # No /docs or /redoc: their pages load scripts from a CDN.
    app = FastAPI(title="DataFoundry", docs_url=None, redoc_url=None)
    csrf_token = secrets.token_urlsafe(32)

    @app.middleware("http")
    async def local_only(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        host = request.headers.get("host", "").rsplit(":", 1)[0]
        peer = request.client.host if request.client else ""
        if host not in _LOCAL_NAMES or not _loopback(peer):
            return JSONResponse({"detail": "Only this machine may call the API."}, 403)
        return await call_next(request)

    @app.exception_handler(api.CatalogError)
    @app.exception_handler(LookupError)
    async def not_found(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 404)

    @app.get("/api/sources")
    def list_sources() -> list[rows.Row]:
        return rows.sources(adapters)

    @app.get("/api/snapshots")
    def list_snapshots(source: str | None = None) -> list[rows.Row]:
        return rows.snapshots(adapters, source)

    @app.get("/api/runs")
    def list_runs(source: str | None = None) -> list[rows.Row]:
        return rows.runs(adapters, source)

    @app.get("/api/runs/{run_id}")
    def run_report(run_id: uuid.UUID) -> Response:
        """The run's report, as `datafoundry report` writes it to run.json."""
        return _json(api.build_report(adapters, run_id).model_dump_json())

    @app.get("/api/datasets")
    def list_datasets(run: uuid.UUID | None = None) -> list[rows.Row]:
        return rows.datasets(datasets, run)

    @app.get("/api/datasets/{dataset_id}")
    def dataset_record(dataset_id: uuid.UUID) -> Response:
        """The SyntheticDataset's record, as `datafoundry dataset report` writes it."""
        return _json(mirage.get_dataset(datasets, dataset_id).model_dump_json())

    @app.get("/api/investigations/{investigation_id}")
    def investigation_report(investigation_id: uuid.UUID) -> Response:
        """The Investigation's report, as `datafoundry autopsy report` writes it."""
        return _json(autopsy.build_report(store, investigation_id).model_dump_json())

    @app.get("/api/csrf")
    def csrf() -> dict[str, str]:
        """The token a Verdict post sends as X-CSRF-Token. Other origins cannot read it."""
        return {"token": csrf_token}

    @app.post("/api/verdicts", status_code=201)
    def post_verdict(
        verdict: VerdictPost, x_csrf_token: Annotated[str, Header()] = ""
    ) -> dict[str, str]:
        """Record a Verdict, as `datafoundry verdict` does. Verdicts never change scores."""
        if not secrets.compare_digest(x_csrf_token.encode(), csrf_token.encode()):
            raise HTTPException(403, "Send the token from GET /api/csrf as X-CSRF-Token.")
        recorded = api.record_verdict(
            adapters,
            verdict.claim_id,
            verdict.decision,
            decided_by=verdict.decided_by or getpass.getuser(),
            note=verdict.note,
        )
        return {"id": str(recorded.id)}

    return app


def serve(app: FastAPI, *, port: int) -> None:
    """Serve `app` on 127.0.0.1 until interrupted. There is deliberately no host argument."""
    # No proxy headers: the peer the loopback check sees is the TCP peer.
    uvicorn.run(app, host=HOST, port=port, proxy_headers=False)


def _loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def _json(document: str) -> Response:
    return Response(document, media_type="application/json")
