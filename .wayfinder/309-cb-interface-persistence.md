---
id: "309"
title: ContractBreaker interface and persistence
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "300"
blocked_by: ["304", "305", "306"]
---

## Question

What is the interface, and what does ContractBreaker store? Decide:

- The CLI commands under `datafoundry` (for example run, report, eval), the offline HTML and JSON report, and the demo (the brief's discover, minimize and report story).
- What is persisted (contracts, test runs, results with their reproducing requests) as immutable, trigger-protected tables in a new migration, which is applied only on request; and what is never stored (response bodies with values, credentials, tokens).
- Structured events and the traceable execution ID for a run (rule 5).
- Whether a FastAPI service waits ([Phase 1 interface](009-phase1-interface.md)).
- An ADR for any hard-to-reverse choice.

Needs the maintainer's decision: the migration and any ADR.

## Resolution (2026-12-08)

The maintainer accepted these recommendations.

- **CLI**, under `datafoundry contract`:
  - `run --spec <file|url> --target sample|<localhost URL> [--allow-local]`: runs the tests and stores the ContractRun and its Violations;
  - `replay <violation-id>`: sends a stored reproduction again;
  - `report <run-id>`: writes an offline `contract_run.json` and `contract_run.html` with the shared report kit (ADR 0012);
  - `verdict <violation-id> accept|reject`: records a Verdict;
  - `eval`: runs ticket 308's benchmark and writes `contract_evaluation.json` and its page.
- **Demo:** `scripts/demo_contractbreaker.py` starts the sample service with one defect on, then discovers, minimizes, replays and reports it.
- **Migration `0007`**, applied only when the maintainer asks: append-only, trigger-protected tables `contract` (the spec and its hash), `contract_run` (target, settings, engine version, seed, budgets, cut short or not), `contract_violation` (check, operation, minimized request or sequence, replay outcome) and `contract_verdict`.
- **Never stored:** credentials (filtered by header name, ticket 310) and response bodies. Schemathesis keeps bodies as they were, so the adapter removes them. The request body sent is kept, since it is generated and needed to replay. Of a response only the status code, the content type, and the schema error's path and message (at most 1 KB) are kept.
  - **One exception (maintainer, 2026-12-09):** ticket 303's regression test and CI report, Schemathesis's pytest file and junit report, are kept as written, with response bodies, in `contract_run_report` (migration `0009`). The pytest tests assert on the bodies, and removing them would mean editing generated code. The credential is still blanked in both, raw, XML-escaped and as a Python literal. Response headers are not in either file.
- **Journal (roadmap item S2.1, 2026-12-24):** migration `0012` adds `contract_run_request`, every request of a run in order, scrubbed like a reproduction, with the response's status and the SHA-256 of its body. The `ndjson` report was meant to be its only source, but it leaves out the requests the own checks send, about 2,000 of 3,000 in a sample run and some of them PUT and DELETE, so `own_checks` logs those and the two are merged by time. Schemathesis's one start-up probe is in neither. A Violation's `failed_at` is its request's position; `contract_run.dropped` counts failures that came without their request or response, which were lost silently before. The journal stops at 20,000 requests or 16 MiB, always a prefix that can be replayed.
- **Replays with history (roadmap item S2.2, 2026-12-24):** migration `0013` adds `contract_violation.replays_failed_with_history`: of three replays on a fresh sample, after the requests the run had sent before the reproduction, how many failed again. Null when not tried: the Violation reproduced every time alone, the target was a user's service, or the journal does not hold the reproduction. See [ADR 0017](../docs/adr/0017-contractbreaker-runs-the-schemathesis-cli.md)'s amendment of 2026-12-24.
- **Shortest history (roadmap item S2.3, 2026-12-24):** migration `0014` adds `contract_violation.shortest_history`, the positions in the journal of the fewest earlier requests found that are enough. The search first tries only the accepted requests that can change state, then leaves out ever smaller runs of requests, and starts no replay after 90 seconds. Null when not searched for, or when the set found did not reproduce the Violation three times more. On the 18 development cases that 0.1.0 found but could not reproduce: all 25 Violations kept one, median 6 requests (1 to 10) out of histories of 50 to 941, and the slowest search took 73 seconds. See [ADR 0017](../docs/adr/0017-contractbreaker-runs-the-schemathesis-cli.md)'s second amendment of 2026-12-24.
- **Rule 5:** each run has a trace ID. Events: `contract_run.started`, `contract_run.completed` (counts only) and `contract_violation.recorded` (IDs only).
- **HTTP API:** read-only endpoints in `datafoundry serve` follow once the CLI works; not in the 60 hours.
- **ADR:** [ADR 0017](../docs/adr/0017-contractbreaker-runs-the-schemathesis-cli.md) (proposed): the pinned Schemathesis CLI in a subprocess behind an adapter.
