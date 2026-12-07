---
id: "302"
title: Prior art for contract testing and defect-injection benchmarks
labels: [wayfinder:research]
status: closed
assignee:
parent: "300"
blocked_by: []
---

## Question

How is API and data contract testing evaluated elsewhere, and what can ContractBreaker's benchmark borrow?

- Published evaluations of API fuzzers and property-based API testers (RESTler, EvoMaster, Schemathesis's own comparisons): what defects they count, on which sample services, and how detection is scored.
- Deliberately defective sample APIs that can be run locally at $0 (licence, size, Python 3.13 and Windows fit), and whether a hand-built service with injected defects is the more honest benchmark.
- Mutation testing and defect injection as a way to score a tester: operators, and how to avoid scoring the tool on defects it was built to find.
- Failure minimization (delta debugging, Hypothesis shrinking): what is known about shrinking multi-request sequences.
- The usual false-positive sources: undocumented but intended behavior, flaky targets, an invalid expectation.

Not a decision; tickets 303 and 308 use the findings.

## Research result (2026-12-06)

Researched for issue #154; the write-up and sources are in [docs/research/302-contractbreaker-prior-art.md](../docs/research/302-contractbreaker-prior-art.md).

- **Evaluations:** RESTler (ICSE 2019) counted new bugs in GitLab and cloud services. Schemathesis's paper (2021) ran fuzzers on 16 containerised services, 30 runs each, deduplicating server errors by code location and every other report once per endpoint. Kim et al. (ISSTA 2022) ran 10 tools on 20 services, one hour and 10 trials each, scoring code coverage and 500s grouped by stack trace. Web Fuzzing Commons (2025, steered by the authors of EvoMaster, Schemathesis, CATS and WuppieFuzz) ran 6 fuzzers on 36 APIs, 10 one-hour runs each, scoring endpoints reached, endpoints with a 500 and coverage with non-parametric tests; EvoMaster led every metric.
- **Lessons for an honest benchmark:** count a fault per kind per endpoint, since "unique" counts can be inflated; a 500 is only one oracle; check a tool's own report against an independent record; never drop a target because it scores badly; keep each run's results with its scripts. Claims of three newer tools, two of them LLM-based, did not reproduce.
- **Defective sample services:** VAmPI (MIT, Flask) and OWASP crAPI (Apache-2.0, several services) hold security flaws, not contract defects, and crAPI is heavy. The Web Fuzzing Dataset's 56 JVM APIs have no labelled list of faults. A small service of our own with recorded injected defects is the more honest benchmark; EvoMaster's HTTP-semantics work (2026) used 9 such artificial APIs.
- **Mutation and injection:** mutants are coupled to 73% of real faults (Just et al., FSE 2014), but the correlation of mutation score with fault detection is weak once suite size is controlled for (Papadakis et al., ICSE 2018). Mutants of the sample's handlers, from the mutmut the repository already runs, make a useful second defect set that nobody hand-picked. Against scoring the tool on defects it was built to find: write the defect list from outside taxonomies first, keep a sealed holdout, include defects expected to be missed, and show the baseline beside the tool.
- **Minimization:** delta debugging (Zeller and Hildebrandt, 2002; for call sequences, Leitner et al., 2007) and Hypothesis's internal reduction (MacIver and Donaldson, ECOOP 2020), which Schemathesis's stateful testing runs on. No published REST benchmark reports a minimization ratio, so ours must be measured, not assumed.
- **False positives:** a spec that says less than the service (unexpected status codes were 436 of Schemathesis's 755 reports in 2021, and its authors say some could be fixed in the schema); flaky targets (flaky tests in 31 of 36 APIs in a 2026 study); a wrong check of our own; rate limits and timeouts. No tool can tell from outside whether the service or the spec is wrong.
- **Recommendation for 303, what a result is:** one record per failure kind per operation (method and path template), with one minimized reproduction (the request or sequence, credentials filtered), the check's message, a replay outcome (flaky unless it fails on 3 of 3 replays), the seed and the engine's version. Not a ranked list. It says the spec and the service disagree; a person's Verdict says which is wrong.
- **Recommendation for 308:** a FastAPI sample service shipped with the module (8 to 10 operations over two related resources, state reset per case, its OpenAPI document frozen as a versioned file). A versioned manifest of defect switches written from outside taxonomies before the module's checks: 3 defects for each of 303's 6 classes (18) for development, a sealed holdout of 6 run once per release, and about 3 known-miss defects. One defect per case with 3 seeds; the clean service as the false-positive control. Metrics: detection per class (a result on the right operation and kind that reproduces), false positives, reproduction rate, sequence length against the manifest's shortest, requests and time; mutation score on mutmut mutants as an extra, never a bar. Baseline: `st run` with defaults, same version and seeds. A first-guess pass bar: detection at least 0.90 in development and 0.80 on the holdout; no false positive on the clean service; every result reproduces; sequences at most one step longer than the shortest; everything the baseline finds plus the own-check defects it misses; the development run under about 2 minutes, in CI. A miss is reported, never tuned away.
