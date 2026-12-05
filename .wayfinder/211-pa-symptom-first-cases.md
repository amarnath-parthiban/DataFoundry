---
id: "211"
title: Symptom-first Failure scenarios
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["206", "210"]
---

## Question

Issue #122: on the benchmark seeds the "blame the earliest anomaly" baseline scores AC@1 1.00, which ties the ranker. Pass bar version 1 requires AC@1 to beat every baseline, so the evaluation misses on that line alone. The cause is the simulator: a failure only shows downstream, and downstream Jobs run later, so the injected node is always the first to deviate by `eventTime`. The brief's worked example, a late input whose symptom shows first, never happens.

Options were:

1. Make the simulator produce cases where a symptom shows before its cause, and keep the bar.
2. Amend the bar to "at least every baseline, and above any baseline below 1.0".
3. Keep the miss as a finding of the MVP.

## Resolution

Decided 2026-12-05: option 1. Pass bar version 1 stays as it is.

- **Scenarios:** three new Failure scenarios of class `late_input`, with the mode `late_start`, at the three ingest Jobs whose output another Job reads: `late-start-invoices`, `late-start-invoice-lines` and `late-start-customers`. The scenario manifest goes to version 2: 21 scenarios, 126 benchmark cases.
- **What happens:** the Job's landing files arrive late, by the magnitude times 4 hours, and the Job starts when they arrive. The Jobs downstream run on their schedule, at the time they would have run had it been on time, and read its output table empty. That is the warehouse's table, truncated at the start of the day. So the downstream Job deviates first, in its row count, its orphans or its nulls. The late Job's START comes hours later, and it loads a normal day. Nothing reruns. The other 18 scenarios are unchanged, apart from their run ids.
- **When a deviation begins:** by `eventTime` alone, the ranker would blame the symptom too. A late start deviates from the moment the Job was due, not from the moment it started. So an observation now has `began_at` as well as `observed_at`. For a measure in seconds that is too large, `began_at` is `observed_at` minus the excess over the healthy median: for a start offset, the time the Job usually starts. Every other observation begins when it is observed. The ranker uses `began_at` for "upstream and earlier" (ticket 210) and for the tie-break. The algorithm version goes to 2.
- **The baseline stays naive:** "earliest anomaly" ranks by the `eventTime` of a node's earliest anomalous observation, as before. It does not use `began_at`, so it is still the strawman its name says.
- **Not changed:** the detectors, the scores, the threshold, the discount and the holdout seeds and magnitudes. Stored Investigations of version 1 still load: `began_at` is optional and defaults to `observed_at`.
- **Narration:** `narrate-eval` covers the 126 cases. The model choice recorded in `docs/AI_ENGINEERING.md` was made on the 108 cases of manifest version 1.
