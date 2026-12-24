# 17. ContractBreaker runs the Schemathesis CLI behind an adapter

Date: 2026-12-08. Status: accepted on 2026-12-10, with ContractBreaker 0.1.0: the module is built and the parser's test on reports recorded from Schemathesis 4.35.0 (`modules/contract_breaker/tests/test_schemathesis_cli.py`) passes. Decided in [ticket 305](../../.wayfinder/305-cb-reuse-hypothesis-schemathesis.md) and [ticket 309](../../.wayfinder/309-cb-interface-persistence.md), from the research of [ticket 301](../research/301-contractbreaker-tooling.md).

## Context

ContractBreaker wraps Schemathesis and builds no engine of its own (rule 12). Schemathesis 4.35.0 offers two ways in:

- **The CLI (`st run`):** all four phases (examples, coverage, fuzzing, stateful) and response learning, which finds links between operations from responses. Reports as `json`, `har`, `junit` and `pytest`.
- **The Python API (`schema.parametrize()`, `schema.as_state_machine()`):** runs under pytest; "Python or pytest runs learn nothing" from responses, and the stateful phase needs a state machine of our own.

Since 4.0, Schemathesis's engine is not a public API, and minor releases change what a run does.

## Decision

- ContractBreaker's application layer defines a port: a spec location, a base URL, the allowed methods, a seed and budgets in; plain domain records out, one per failure. The domain never imports Schemathesis or Hypothesis (rule 8).
- The infrastructure adapter runs the pinned `st run` in a subprocess, deterministically (`--seed`, `--generation-deterministic`, `--workers 1`, `--generation-database none`), with the method, rate and time limits of ticket 310, and writes `--report json,har` into a temporary directory of its own. It parses those reports into the port's records and removes credentials and response bodies before anything is stored (ticket 309).
- Schemathesis's version is pinned exactly and recorded with every ContractRun. It is moved only on purpose, with ticket 308's benchmark run again.

## Consequences

- All four phases and response learning are available, and Schemathesis's internals stay out of DataFoundry's process.
- The report format can change between versions, so the parser is tested on a report recorded from the pinned version.
- Each run starts a process; its cost is part of ticket 308's run-time bar.
- Replacing Schemathesis, or moving to its Python API, changes only the adapter.

## Spike on the pinned version (2026-12-08)

Ticket 301 left open whether the `json` report carries each failure's request. On 4.35.0 it does not: it holds counts per failure type, the stop reason and the version. The `ndjson` report does: each `ScenarioFinished` event carries every case, its checks with their codes and messages, and each request and response, with stateful steps linked by `parent_id`. The adapter therefore writes `--report json,ndjson`, not `json,har`: `json` for the run's summary, `ndjson` for the failures. The parser test uses a recording made by `modules/contract_breaker/tests/fixtures/record_reports.py`.

Three more findings, each handled in the adapter:

- `--generation-deterministic` cannot be combined with `--generation-database`, and makes Schemathesis ignore `--seed`. The seed is still recorded with each ContractRun; ticket 308's three seeds give three identical runs until generation is made seeded rather than deterministic.

  **Correction, 2026-12-23:** the seed does have an effect, and the three seeds give three different runs. In Schemathesis 4.35.0 a seed the user gives takes precedence over `--generation-deterministic`, and the adapter always gives one; only a seed Schemathesis generates itself is ignored. In the published development report (`reports/contract/v0.1.0/development/contract_evaluation.json`) the runs on the clean service sent 967, 1,207 and 1,182 requests for seeds 0, 1 and 2, the same numbers for ContractBreaker and for plain Schemathesis, and detection differs between seeds for 5 of the 21 defects. The decision above does not change.

- With POST, PUT, PATCH and DELETE operations excluded, the coverage phase still sends those methods to the remaining paths to look for a 405. Against a user's service the adapter sets `phases.coverage.unexpected-methods = []`.
- Schemathesis already masks `Authorization` in its reports. ContractBreaker filters credentials itself as well, since that masking is not part of the decision.

## Spike on replay (2026-12-08)

`contract replay` and the replay outcome of ticket 303 use Schemathesis's own replay, not a sender of ContractBreaker's own (rule 12). `st run` writes a crash file per failure into its cache, which the adapter points into the run's temporary folder. The file holds the request sequence and the stateful links. `st replay <file> --url <pinned> --schema-location <spec>` sends the sequence again, takes each linked value from the live response, and runs the failed check again. It exits 0 when every check passes, 1 when one fails again on any of up to three attempts, and 2 when it cannot decide. One crash file per invocation makes the exit code that one Violation's outcome. Findings:

- Schemathesis's sanitization masks every field whose name contains `auth`, so `author_id` too, in its reports and crash files. Replay then sends `[Filtered]`. The adapter turns it off and filters credentials itself, from the reports and from the crash file it stores (credential and listed headers, the secret value anywhere). A masked `Authorization` is supplied again from the config's `${NAME}` on replay; a test replays with a credential set.
- A stored crash file keeps no response body or header and no curl sample, and each check's message is cut to its first paragraph. Response bodies are not stored there (ticket 309).
- Since 2026-12-09 the adapter also writes `--report junit,pytest` and keeps both files with the run (ticket 303, migration `0009`): the credential blanked in its raw, XML-escaped and Python-literal forms, response bodies kept, as ticket 309's one exception.
- `max-redirects` and `rate-limit` go into the config file as well as on the command line, since `st replay` has no such flags.
- Schemathesis writes a crash file only for the first failure with a given fingerprint, and that is usually a one-step fuzzing case. Against the sample service, every defect needs an author or a book made earlier in the run, so a one-step reproduction depends on state other scenarios made. Replayed right after the run, against the same service, it reproduces unless a later scenario deleted that state (`author_without_name`: 0 of 3; `book_title_server_error`: 3 of 3). Against a fresh sample it does not reproduce. The `ndjson` report holds self-contained stateful chains for most of these defects, such as `POST /authors` then `GET /authors/{author_id}`, but Schemathesis writes no crash file for them. Ticket 308's "reproduces on replay" needs a decision before `eval` is built: build crash files from those chains, make the sample service keep the state its defects need, or count the replay made right after the run.

**Decision (2026-12-08):** the maintainer chose the last. `eval` counts a Violation as reproducing on replay from the replays made right after its run, against the same service, which `contract run` already stores as `replays_failed`. A Violation that reproduces on fewer than all three is a miss of the class "not reproducible (flaky)", as for `author_without_name` above. A later `contract replay` on a fresh sample can show 0 of 3 for the same Violation: that is the state it lacks, not a change of outcome, and eval never reads it.

**Amendment (2026-12-24, status: accepted by the maintainer on 2026-12-24, roadmap item S2.2):** a Violation of the sample service that does not reproduce on all three replays alone is replayed three more times, each on a sample started afresh. ContractBreaker first sends the requests the run had sent before the reproduction, from its journal (migration `0012`), then runs `st replay` as before. This is the one place where ContractBreaker sends requests itself. It only rebuilds the state: Schemathesis still sends the reproduction and its check still decides, so rule 12 holds. If any answer to those requests differs from the recorded one, in status or in the hash of its body, the replay is inconclusive. The outcome is stored beside `replays_failed`, as `replays_failed_with_history`, and never replaces it. Requests sent between the steps of a multi-step reproduction are not sent again, so a failure they caused stays lost. A user's service cannot be started afresh, so it gets none of this. `eval` does not make these replays, and its count is unchanged: whether they count as detections is the maintainer's decision MD-05.

**Amendment (2026-12-24, status: accepted by the maintainer on 2026-12-24, roadmap item S2.3):** when all three replays with the whole history reproduce a Violation, ContractBreaker searches for the fewest earlier requests that are enough. It sends a part of the history to a sample started afresh, runs `st replay`, and keeps the part if the failure comes back. Unlike a replay with the whole history, this does not require the recorded answers: with requests left out, other answers are expected, such as other IDs. Schemathesis's check still decides, and a result is kept only when it reproduces three times more. It is stored as `shortest_history` and changes neither count. The search starts no replay after 90 seconds. Unless that limit ended it, leaving out any one more request loses the failure, but a shorter set of other requests may exist.

**Decision on the benchmark (maintainer, 2026-12-24, MD-05):** `eval` now makes the replays with history too, for ContractBreaker and for the baseline, and a Violation that reproduces on all three counts as reproduced. The rate without them is reported beside it. This replaces the last sentence of the S2.2 amendment above. The bar's limits do not change, and the 0.1.0 reports stay as they are. `eval` does not search for the shortest history.


## Own checks (2026-12-08)

Ticket 303's class 6 is three Schemathesis custom checks in `infrastructure.own_checks`. The adapter names the module in `SCHEMATHESIS_HOOKS` for `st run` and for `st replay`, so Schemathesis imports it in its own process and never in ours. A Violation of an own check is parsed, stored and replayed like any other.

- `safe_method_changes_nothing` (RFC 9110, 9.2.1): a GET that succeeded is sent again and must answer the same.
- `repeated_request_same_effect` (RFC 9110, 9.2.2):
  - a PUT that succeeded is sent again and must answer the same;
  - a DELETE that succeeded is sent again and must leave its collection's GET as the first DELETE left it.
- `declared_invariant`: `RunSettings.invariant`, in the form `<collection path> <field> <resource path>`, is checked after each DELETE that succeeded. Every value of the field in the collection must resolve through the resource path. The sample service declares `/books author_id /authors/{author_id}`.

A check sends its extra requests through `case.call`, to the base URL of the response it checks, because `st replay` gives a case no base URL of its own. The run's rate limit applies to these requests, since Schemathesis's transport applies it. A user's service gets no PUT or DELETE (ticket 310), so only the GET check runs against it, and it doubles the GETs.

The spike on the sample, seed 0:
- Every class-6 defect is found. The clean service still breaks no check.
- The clean run takes 29 s instead of 10 s.
- The invariant first checked every item after every write. That took 152 s and named every later request that saw the broken state. It now runs after DELETEs only, resolves each distinct value once, and skips values it has already reported. As a result, it names the DELETE that broke the invariant.
- The GET defect reproduces 3/3 right after the run. The PUT and DELETE ones reproduce 0/3, because their one-step crash files depend on state the run had already changed. Under the replay decision above, eval counts them as "not reproducible (flaky)".

The own checks send their extra requests through one kept-alive `requests.Session`. A new connection for each request left thousands of sockets in TIME_WAIT. With `contract eval` running 8 cases at once, Windows ran out of ports (`WinError 10048`), and most cases failed with a Schemathesis "Network Error".

A user cannot declare an invariant from the CLI yet. The check runs only after DELETEs, which a user's service never receives.

## First benchmark (2026-12-08)

`contract eval` on ticket 308's development split ran 3 seeds and 8 cases at a time on a 16-thread Windows machine. It does not meet pass bar version 1:

- Detection was 0.65 for ContractBreaker and 0.59 for plain Schemathesis, against a bar of 0.90. The own checks found 3 of their 9 cases.
- Every miss is a result that reproduced on 0 of its 3 replays, or a defect never found. The one-step crash files of state-dependent results fail on replay, as for the own checks above. This hits both tools equally.
- No result appeared on the clean service.
- The run took 372 s, against a bar of about 120 s.

These are reported as misses. The bar is unchanged.
