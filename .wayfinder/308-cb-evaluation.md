---
id: "308"
title: ContractBreaker evaluation suite
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "300"
blocked_by: ["302", "303"]
---

## Question

How is ContractBreaker shown to work honestly? Decide:

- The benchmark: sample targets with a known list of injected defects (the brief: 'inject known defects, demonstrate discovery, reproduction and reporting'; three deliberately vulnerable APIs), and how defects are injected and recorded so ground truth is not written to suit the tool.
- Metrics: defect detection rate, false-positive rate, failure minimization ratio (the brief's 30 operations to 2), mutation coverage, run time.
- Baselines: Schemathesis with its defaults and no ContractBreaker layer, so the module has to add something measurable.
- Pass bars, miss classes, and a sealed set of defects not used while building.
- What runs in CI and what runs locally.

Needs the maintainer's decision: the pass bars, as they were for the earlier modules.

## Resolution (2026-12-07)

The maintainer accepted the recommendation of the research (`docs/research/302-contractbreaker-prior-art.md`).

- **Sample service:** a small FastAPI service shipped with the module: about 8 to 10 operations over two related resources, state in memory or SQLite and reset for each case, so POST and DELETE are safe to send. Its OpenAPI document is frozen as a versioned file, so a FastAPI upgrade cannot change the contract under test.
- **Defect catalogue:** each defect is a named switch, off by default, listed in a versioned JSON manifest: id, class, operation, the injection, whether plain Schemathesis is expected to find it, and, for a sequence, the length of the shortest reproduction. It is written from outside taxonomies (WFC fault types, RFC 9110 method semantics, published defect studies) before ContractBreaker's own checks are written, and never edited to fit results; a change bumps its version.
- **Size:** three development defects for each of ticket 303's six classes (18); a sealed holdout of one more per class (6), written at the same time and run once per release; about 3 known-miss defects outside the classes (a business rule the spec does not state, a defect triggered by one specific value, an authorization flaw), reported as expected misses.
- **Cases and controls:** one defect switched on per case, with 3 seeds. The clean service (no switch on) is the false-positive control, with the same seeds; any result on it is a false positive.
- **Metrics:** detection rate per class and overall (a defect counts as found only if a result names its operation and a matching check and reproduces on replay; since 2026-12-24 also on a replay with its history, counted apart, MD-05); false positives on the clean service, and results in a case that are not the injected defect; reproduction rate; for sequence defects, the reproduction's length against the manifest's shortest; requests sent and wall time per case. A mutation score on mutmut mutants of the handlers, run weekly, is an extra measure, never a bar.
- **Baseline:** `st run` with its defaults, on the same pinned version and seeds. Both rows are shown on every report.
- **Pass bar, version 1** (a first guess; changing it bumps the version):
  - detection at least 0.90 on the development defects and at least 0.80 on the holdout;
  - no false positive on the clean service in any seed;
  - every reported result reproduces on replay;
  - every sequence reproduction at most one step longer than the manifest's shortest;
  - ContractBreaker finds every defect the baseline finds, and at least the own-check defects the baseline misses;
  - the development run takes under about 2 minutes.

  A miss is reported, never tuned away.
- **Miss classes:** not reached (no valid request got through); reached but not detected (no check for it); detected under the wrong operation or check; not reproducible (flaky); and, for a false positive, the spec or our own check is wrong.
- **Reproduces on replay (2026-12-08):** counted from the three replays made right after the run, against the same service (`replays_failed`); a later `contract replay` is not read. The maintainer chose this after the replay spike in [ADR 0017](../docs/adr/0017-contractbreaker-runs-the-schemathesis-cli.md).
- **Cases in parallel (2026-12-08):** to approach the 2-minute bar, `contract eval` runs cases at the same time, each in its own process with its own sample service on a free port (`--workers`). The maintainer chose this.
- **Operation of a stateful result (2026-12-08):** Schemathesis names the request a stateful check fails on, which is the one after the defect's operation: `use_after_free` fails on the GET after the DELETE, and `ensure_resource_availability` on the request after the POST. A result counts for a defect when its check is the defect's and the defect's operation is the failing request or one of the requests in its reproduction. Schemathesis keeps the DELETE out of a `use_after_free` reproduction, so that check counts when its GET has the path of the defect's DELETE. The manifest is unchanged. "Not reached" and "reached but not detected" are both reported as `not_detected`, because a run does not record which operations got a valid request through.
- **Own-check misses and time (roadmap item S2.4, 2026-12-24):** 0.1.0 missed 6 of the 9 own-check cases, all with one cause: the check had failed as it should, and the replays then came too late, when the run had removed the state they needed. They are `book_put_not_idempotent` and `book_delete_repeated_removes_another`, three seeds each. With history all 9 count. Time by phase, for seed 0 (44 runs, 8 at a time, 1,370 s of case time, 190 s of wall time): `st run` 691 s (50%), the replays alone 448 s (33%), the replays with history 209 s (15%), of which sending the history is 10 s for ContractBreaker and 6 s for the baseline. A replay takes about 3 s, whatever it sends. So the `st run`s of three seeds alone come to about 260 s at 8 at a time: faster replays cannot bring this benchmark under 120 s on that machine. The time bar itself is the maintainer's open question in MD-05.
- **Holdout version 2 (roadmap item S2.5, 2026-12-24, approved by the maintainer as MD-06):** six new defects, one per class, replace the holdout in `defects.json`, whose version is now 2. Version 1 was opened for 0.1.0 and its result shaped later work; it stays in tag `cb-v0.1.0`. The development defects, the known misses and the pass bar did not change.
  - **Author:** a separate Claude session, started from commit `f910aa7`, before the work on replay with history, and limited to a list of files. It was not allowed to read the checks, the engine, the benchmark code, any report, or any commit or pull request text. It reports that it saw no past result. A first author session stopped before writing anything, because commit messages had told it which development defects were missed.
  - **Sealed:** the SHA-256 of `defects.json` as committed, with LF line endings, is `f94d37c805c69064a33768c8399bf0d7d0e7c1a701e95ac405ba0b94fa561d65`. Nothing has been evaluated on the new defects. The session that builds ContractBreaker checked the hash, the counts and the changed files with a script that prints no contents, and has not read the defects.
  - **Limit of the seal:** the file is in the repository, so the seal is a rule and a hash, not a lock. Whoever works on ContractBreaker does not read the `holdout` entries, their switches in `sample_service.py` or their tests before the release.
  - **Opening:** once, for the release reports of 0.2.0, and only when the maintainer approves it.
- **CI and local:** the development benchmark runs in CI, with the sample on `127.0.0.1` on a free port; the holdout runs once per release; a user's localhost service never runs in CI.
