# 15. A local HTTP API without authentication

Date: 2026-12-05. Status: accepted (decided by the maintainer on issue #70; [ticket 019](../../.wayfinder/019-local-http-api.md) has the details). Amends [ticket 009](../../.wayfinder/009-phase1-interface.md), which deferred FastAPI and React.

## Context

DataFoundry's surfaces were the `datafoundry` CLI and offline HTML pages. The use-case functions behind each module's `api` were built as the seam a later API would wrap. With three modules shipped, a reviewer should be able to browse sources, runs, datasets and Investigations and record a Verdict from a page. That means something listens on a port, which the threat model ruled out ("nothing listens"), and a second app beside `apps/cli`.

## Decision

- **A second composition root, `apps/api`.** A FastAPI app over the modules' `api` only, under the same import-linter contract as `apps/cli`. It reads no configuration: `create_app` takes the app state, and `datafoundry serve` builds it. The CLI's list rows move into `datafoundry_api.rows` so both surfaces show the same rows, so `apps/cli` depends on `apps/api`. Not microservices: it is the same process as the CLI command that starts it.
- **Read-only, plus Verdicts.** No endpoint reads a source or starts work.
- **Localhost only, no authentication.** It listens on `127.0.0.1` with no option for another address, and refuses requests from a non-loopback peer or with a `Host` other than `127.0.0.1` or `localhost` (DNS rebinding).
- **No CORS; CSRF by a per-process secret header** on the one write, `POST /api/verdicts`.
- **`apps/web` is a Vite, React and TypeScript page** that reaches the API through Vite's proxy.

## Consequences

- The threat model gains a listening surface; its section "The HTTP API" lists the controls, and "Not covered" now says a network-exposed service, a tunnel or a reverse proxy are unsupported.
- Adding authentication later (several users, or a network-facing deployment) is a new decision: the CSRF token is not a credential, and the loopback check would have to give way to it.
- A later worker or separate API process brings per-request trace IDs and OpenTelemetry (ticket 013); until then `serve` logs under one trace ID.
- The repo gains a Node toolchain for `apps/web`, outside the uv workspace; CI type-checks and bundles it in its own job.
- Loopback is not one user: every local process and account can call the API, so `serve` is not for shared machines (threat model, "Not covered").
