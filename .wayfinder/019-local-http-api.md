---
id: "019"
title: A local HTTP API and web page over the use cases
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["009", "014"]
---

## Question

[Phase 1 interface](009-phase1-interface.md) deferred FastAPI and React until after the Schema Archaeologist MVP; Schema Archaeologist, Data Mirage and Pipeline Autopsy have since shipped. Everything is a CLI plus static offline pages, so a reviewer cannot click through a source, its runs, Verdicts and datasets without the terminal, and a Verdict must be typed by claim ID (issue #70). What does a first API cover? Does `apps/web` come with it? And what changes in the threat model once something listens on a port, since its "nothing listens" assumption ends?

## Resolution

Decided by the maintainer on 2026-12-05, on #70. Inputs: [Phase 1 interface](009-phase1-interface.md), [Repo skeleton, packaging layout and CI](014-repo-skeleton.md), [Structured events and execution IDs in Phase 1](013-events-and-execution-ids.md), `docs/THREAT_MODEL.md`. [ADR 0015](../docs/adr/0015-local-http-api-without-authentication.md) records the architectural part.

- **Scope:** read-only browsing plus Verdict posting. The endpoints are `GET /api/sources`, `/api/snapshots?source=`, `/api/runs?source=`, `/api/runs/{id}` (the run's report, the same JSON as `run.json`), `/api/datasets?run=`, `/api/datasets/{id}` (the record, as `dataset.json`), `/api/investigations/{id}` (as `investigation.json`), `/api/csrf`, and `POST /api/verdicts`. Nothing that reads a source or starts work (`analyze`, `generate`, `autopsy ingest` and the rest) is exposed; those stay CLI commands.
- **`apps/api`:** distribution `datafoundry-api`, import `datafoundry_api`. It is a composition root like `apps/cli`: it imports only the modules' `api`, and the import-linter contract "Apps use only the module api" covers it. FastAPI wraps the existing use-case functions, with no domain change. `create_app(adapters, datasets, store)` takes the app state, because only the CLI reads configuration: `datafoundry serve` builds the state from `DATAFOUNDRY_DATABASE_URL` and passes it. The rows the CLI's list commands print move to `datafoundry_api.rows`, so both surfaces return the same rows; `apps/cli` depends on `apps/api` for them and for `serve`.
- **`apps/web`:** in scope, minimal: Vite, React and TypeScript. The first page lists sources and runs, shows a run's claims and posts a Verdict on one. It reaches the API through Vite's dev-server proxy, so it is same-origin; `datafoundry serve` does not serve the page yet. The proxy passes the browser's `Host` on, so the API's rebinding check sees it. The dev and preview servers listen on 127.0.0.1 with a fixed port and send `X-Frame-Options: DENY` and `frame-ancestors 'none'`, so no page can frame them into a Verdict click. CI runs `npm ci --ignore-scripts` and `npm run build`; Dependabot proposes npm updates a week after release.
- **Binding:** `datafoundry serve [--port 8000]` listens on `127.0.0.1` only, with no option for another address. The app also refuses (403) any request whose TCP peer is not a loopback address, so running it under another server bound elsewhere still answers this machine only. Proxy headers are ignored.
- **No authentication**, because only this machine can connect. That trusts every local process: any process under any OS account, and possibly a container through `host.docker.internal`, can call the API, read the reports, fetch the CSRF token and post Verdicts recorded under the serving user's name. Do not run `serve` on a shared machine. Handing the token only to the user (printed at startup, or in a file only they can read) is a follow-up.
- **DNS rebinding:** every request must carry a `Host` of `127.0.0.1` or `localhost`, any port, or it gets a 403.
- **CSRF:** a per-process secret header. Every request other than GET or HEAD, so `POST /api/verdicts`, must carry `X-CSRF-Token` equal to 32 random bytes made at startup, which `GET /api/csrf` returns; the comparison is constant-time. The same check, made before the body is read, refuses an `Origin` other than `http://127.0.0.1` or `http://localhost` (any port; `null` too) and a missing or over-32-KiB `Content-Length`. No other origin can read the token (no CORS, and the Host check stops rebinding), and a custom header cannot be sent cross-origin without a preflight that fails. A double-submit cookie was rejected because cookies are not isolated by port: any other site on `127.0.0.1` could read or set it. The token changes at every start; the page fetches it again.
- **CORS:** none. No response carries `Access-Control-Allow-Origin`. Vite's own dev-server CORS is turned off too, so another local origin cannot read the API through the proxy.
- **Verdicts:** the same `record_verdict` use case as `datafoundry verdict`. The body is validated first (`accept` or `reject`, a note of at most 2,000 characters, no other fields). `decided_by` defaults to the OS user running `serve`. Verdicts still never change scores. (Amended 2026-12-06 by [ticket 017](017-sa-verdict-learning.md), issue #152: a reject posted here, as through the CLI, keeps its claim from being selected in later runs of the DataSource.)
- **No `/docs` or `/redoc`:** FastAPI's pages load scripts from a CDN. `/openapi.json` stays.
- **Response headers:** every response, refusals included, carries `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` and `X-Frame-Options: DENY`. `CatalogError` and `LookupError` give a 404 with the use case's message; an unexpected `KeyError` or `IndexError` gives a plain 500.
- **Events:** `serve` is one CLI invocation with one trace ID, bracketed by `command.started` and `command.completed`, and a Verdict posted through it emits `verdict.recorded` under that trace ID. Reads log nothing. Per-request trace IDs and OpenTelemetry wait for a separate worker or API process (ticket 013).
- **Dependencies:** `fastapi` and `uvicorn` in `apps/api`; `httpx` in the `dev` group for FastAPI's `TestClient`. In `apps/web`, Vite, React and TypeScript with a committed `package-lock.json`.
- **Not in this slice:** listing Investigations (the `InvestigationRepository` port has no list method), snapshot and run diffs, export, serving the built page from `datafoundry serve`, and handing the CSRF token only to the user. Each is a follow-up on #70.
