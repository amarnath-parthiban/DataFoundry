"""The HTTP API: the modules' use cases as JSON, for one person on this machine.

Ticket 019 and ADR 0015. It listens on 127.0.0.1 only and has no authentication, so every
request must come from a loopback address with a local Host header, and every write must carry
the per-process CSRF token and no foreign Origin. There is no CORS: other origins cannot read a
response. The token is written only into the built page served at `/` (issue #213).
"""

import getpass
import ipaddress
import mimetypes
import secrets
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from contract_breaker import api as contract
from data_mirage import api as mirage
from datafoundry_api import rows
from intent_compiler import api as intent
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api

HOST = "127.0.0.1"
# The names a page served from this machine sends as its Host. Any other name is a page whose
# DNS name was pointed at 127.0.0.1 (DNS rebinding), and would otherwise count as same-origin.
_LOCAL_NAMES = frozenset({"127.0.0.1", "localhost"})
# A Verdict with a 2,000-character note, every character escaped, fits in this.
MAX_BODY = 32 * 1024
# The page runs only its own scripts and styles, talks only to this server and cannot be
# framed; an injected name can run nothing. API responses carry it too, harmlessly.
CONTENT_SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';"
    " img-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none';"
    " frame-ancestors 'none'"
)
# Windows maps .js to text/plain in its registry, which nosniff makes the browser refuse.
for _type, _suffix in (("text/javascript", ".js"), ("text/css", ".css")):
    mimetypes.add_type(_type, _suffix)
_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    # No other origin may load a response, the page and its token included, even opaquely.
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
}


class VerdictPost(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: uuid.UUID
    decision: api.Decision
    note: str | None = Field(default=None, max_length=2000)
    decided_by: str | None = Field(default=None, min_length=1, max_length=200)


def create_app(
    adapters: api.Adapters,
    datasets: mirage.DatasetRepository,
    store: autopsy.Store,
    intents: intent.IntentStore,
    contracts: contract.ContractRunRepository,
    web: Path | None = None,
) -> FastAPI:
    """The API over the given app state, and the built page in `web` at `/` when given. Only
    the CLI reads configuration, so it passes them."""
    # No /docs or /redoc: their pages load scripts from a CDN.
    app = FastAPI(title="DataFoundry", docs_url=None, redoc_url=None)
    csrf_token = secrets.token_urlsafe(32)

    @app.middleware("http")
    async def local_only(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = _refusal(request, csrf_token) or await call_next(request)
        response.headers.update(_HEADERS)
        return response

    @app.exception_handler(api.CatalogError)
    @app.exception_handler(intent.IntentRefusedError)  # only an unknown Plan or PlanRun here
    @app.exception_handler(LookupError)
    async def not_found(request: Request, error: Exception) -> JSONResponse:
        if isinstance(error, KeyError | IndexError):
            raise error  # a bug, not a missing record: a plain 500, without the raw key
        return JSONResponse({"detail": str(error)}, 404)

    @app.get("/api/overview")
    def overview() -> dict[str, list[rows.Row]]:
        return rows.overview(adapters, datasets, store, intents, contracts)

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

    @app.get("/api/runs/{old_id}/diff/{new_id}")
    def run_diff(old_id: uuid.UUID, new_id: uuid.UUID) -> Response:
        """The two runs' claims compared, as `datafoundry run diff` writes diff.json (issue
        #211). Both runs must have completed on one source."""
        return _json(api.diff_runs(adapters, old_id, new_id).model_dump_json())

    @app.get("/api/runs/{run_id}/export")
    def export_run(
        run_id: uuid.UUID,
        export_format: Annotated[api.ExportFormat, Query(alias="format")] = api.ExportFormat.SQL,
        min_confidence: Annotated[float | None, Query(ge=0.0, le=1.0)] = None,
    ) -> dict[str, object]:
        """The run's accepted Keys and Relationships as DDL, DBML or Mermaid text, as
        `datafoundry export` prints them, with the Findings of exported Relationships the data
        contradicts (issue #212). Text only: trying the DDL on a shadow database starts work,
        so it stays a CLI option."""
        exported = api.export_run(adapters, run_id, min_confidence=min_confidence)
        return {
            "format": export_format.value,
            "text": api.render(exported, export_format),
            "findings": [{"id": str(f.id), "message": f.message} for f in exported.findings],
        }

    @app.get("/api/datasets")
    def list_datasets(run: uuid.UUID | None = None) -> list[rows.Row]:
        return rows.datasets(datasets, run)

    @app.get("/api/datasets/{dataset_id}")
    def dataset_record(dataset_id: uuid.UUID) -> Response:
        """The SyntheticDataset's record, as `datafoundry dataset report` writes it."""
        return _json(mirage.get_dataset(datasets, dataset_id).model_dump_json())

    @app.get("/api/investigations")
    def list_investigations() -> list[rows.Row]:
        return rows.investigations(store)

    @app.get("/api/investigations/{investigation_id}")
    def investigation_report(investigation_id: uuid.UUID) -> Response:
        """The Investigation's report, as `datafoundry autopsy report` writes it."""
        return _json(autopsy.build_report(store, investigation_id).model_dump_json())

    # Intent Compiler, read-only (issue #189): an Approval over HTTP needs its own threat model.
    @app.get("/api/intent-catalog")
    def intent_catalog(source: str) -> Response:
        """What an Intent over `source` may name: its latest snapshot's tables, and the joins that
        `intent compile` finds known. The page builds an Intent's text from it (roadmap item S5.4);
        checking, compiling and running that text stay CLI commands."""
        found = intent.SchemaArchaeologistSources(adapters).source(source)
        if found is None:
            raise LookupError(f"No DataSource named {source!r} is registered.")
        return _json(found.model_dump_json())

    @app.get("/api/plans")
    def list_plans() -> list[rows.Row]:
        return rows.plans(intents)

    @app.get("/api/plans/{plan_id}")
    def plan_report(plan_id: uuid.UUID) -> Response:
        """The Plan's report, as `datafoundry intent plan --out` writes it to plan.json."""
        return _json(intent.plan_report(intents, plan_id).model_dump_json())

    @app.get("/api/plan-runs")
    def list_plan_runs() -> list[rows.Row]:
        return rows.plan_runs(intents)

    @app.get("/api/plan-runs/{run_id}")
    def plan_run_report(run_id: uuid.UUID) -> Response:
        """The PlanRun's report, as `datafoundry intent report` writes it to plan_run.json."""
        return _json(intent.run_report(intents, run_id).model_dump_json())

    # ContractBreaker, read-only: running and replaying send requests, so they stay CLI commands.
    @app.get("/api/contract-runs")
    def list_contract_runs() -> list[rows.Row]:
        return rows.contract_runs(contracts)

    @app.get("/api/contract-runs/{run_id}")
    def contract_run(run_id: uuid.UUID) -> rows.Row:
        """The ContractRun and its Violations: not contract_run.json, which holds the requests."""
        return rows.contract_run(contracts, run_id)

    if web is not None:
        page = with_token((web / "index.html").read_text(encoding="utf-8"), csrf_token)
        app.mount("/assets", StaticFiles(directory=web / "assets"))

        @app.get("/", include_in_schema=False)
        def index() -> HTMLResponse:
            """The built page with this process's CSRF token in it: the one place the token is
            given out (issue #213), and other origins cannot read it."""
            return HTMLResponse(page)

    @app.post("/api/verdicts", status_code=201)
    def post_verdict(verdict: VerdictPost) -> dict[str, str]:
        """Record a Verdict, as `datafoundry verdict` does: a reject keeps its claim from being
        selected in later runs of the source (ticket 017). The middleware has checked the CSRF
        token and the body's length."""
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


def with_token(page: str, csrf_token: str) -> str:
    """The page with the token in a `csrf-token` meta element, which its script reads."""
    if page.count("</head>") != 1:
        raise ValueError("The built page has no single </head>; build apps/web again.")
    meta = f'<meta name="csrf-token" content="{csrf_token}" />'  # URL-safe base64: no escaping
    return page.replace("</head>", f"{meta}\n</head>")


def _refusal(request: Request, csrf_token: str) -> Response | None:
    """The response that refuses `request`, or None. Checked before the body is read."""
    host = request.headers.get("host", "").rsplit(":", 1)[0]
    if host not in _LOCAL_NAMES or not _loopback(request.client.host if request.client else ""):
        return _error(403, "Only this machine may call the API.")
    if request.method in ("GET", "HEAD"):
        return None
    origin = request.headers.get("origin")
    if origin is not None and not _local_origin(origin):
        return _error(403, "Writes from another origin are refused.")
    token = request.headers.get("x-csrf-token", "")
    if not secrets.compare_digest(token.encode(), csrf_token.encode()):
        return _error(403, "Send the token in the page at / as X-CSRF-Token.")
    length = request.headers.get("content-length", "")
    if not (length.isascii() and length.isdigit()):
        return _error(411, "Send a Content-Length.")
    if int(length) > MAX_BODY:
        return _error(413, f"The body may be at most {MAX_BODY} bytes.")
    return None


def _local_origin(origin: str) -> bool:
    """`http://127.0.0.1` or `http://localhost`, any port. `null` and other origins are not."""
    parts = urlsplit(origin)
    return parts.scheme == "http" and parts.hostname in _LOCAL_NAMES


def _loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def _error(status: int, detail: str) -> Response:
    return JSONResponse({"detail": detail}, status)


def _json(document: str) -> Response:
    return Response(document, media_type="application/json")
