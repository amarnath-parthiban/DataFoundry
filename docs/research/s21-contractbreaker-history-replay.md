# Replaying a lost Violation with its history (roadmap item S2.1, first step)

Research result, 2026-12-24. Stage 2 of the [roadmap](../project-reinvention/12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md) rests on an inferred cause for finding F-01: ContractBreaker finds a defect and then fails to replay it because the replay lacks the state earlier requests made. The roadmap says to test that by hand first, and to stop if it fails.

**Answer: the cause is confirmed on every case tried. Stage 2 can go ahead.**

## Method

Eight development defects that the published development evaluation (`reports/contract/v0.1.0/development/`) lists as "not reproducible" for the seed used: seed 1 for `author_served_after_delete`, seed 0 for the rest. The holdout was not used.

1. A wrapper around the sample service recorded every request it received, in order, with the response. The normal run followed, with its three replays.
2. For each Violation that failed 0 of 3 replays, the failing request *k* was found in the record by its method, target, body and status. Where several requests were identical, the first whose answers differ from those of a service without the defect was taken, because Schemathesis's report does not say which one failed.
3. Requests 1 to *k*, and the four after it (an own check sends follow-up requests), went to a fresh service with the same defect, three times. Each response was compared with the recorded one, status and body.
4. Two controls: the failing chain alone on a fresh service, and the same history on a service without the defect.

## Result

| Defect | Lost Violations | *k* | Requests in the run | Replayed with history | Seconds per replay |
|---|---|---|---|---|---|
| `book_put_unknown_author_server_error` | 2 | 175 | 2,461 | 3 of 3 | 0.33 |
| `author_without_name` | 1 | 52 | 3,223 | 3 of 3 | 0.22 |
| `book_year_as_string` | 1 | 193 | 2,359 | 3 of 3 | 0.33 |
| `book_delete_undocumented_status` | 1 | 208 | 3,082 | 3 of 3 | 0.33 |
| `author_served_after_delete` | 1 | 959 | 2,862 | 3 of 3 | 0.93 |
| `book_put_not_idempotent` | 1 | 131 | 2,960 | 3 of 3 | 0.33 |
| `book_delete_repeated_removes_another` | 1 | 208 | 2,062 | 3 of 3 | 0.33 |
| `book_negative_year_accepted` | 3 | 82 and 87 | 2,836 | 3 of 3 | 0.22 to 0.25 |

All 11 Violations had failed 0 of 3 replays. With their history, every response in the sequence matched the recorded one, not only the failing one. Neither control gave the recorded answers for any of them: the chain alone did not reproduce a single one, so a clean start without the history is not enough.

## What it means for the design

- **The history is what matters.** Restarting the service and sending only the failing chain would not recover these cases.
- **Replay is cheap here**: under a second for 959 requests. The cost is in shortening the history (S2.3), not in replaying it.
- **The record must hold whole bodies.** A first attempt recorded what the application read. A request refused with 405 is refused before its body is read, so its body was missing, and replaying it broke the connection. Recording on the sending side avoids this.
- **The failing request must be named.** Matching by content was ambiguous for 5 of the 11 Violations (up to 228 identical requests). The journal needs a position for each failure.

## Limits

- The comparison is of responses, not of Schemathesis's verdict. The checks involved decide from the responses, so the same responses should give the same failure, but the checks were not run again.
- The sample service numbers its records from 1 after a restart and handles one request at a time. A service with random identifiers or concurrent requests may not replay this way (risk RK-01).
- Eight defects at one seed each, out of 18 lost cases. This says nothing yet about the bar; the development evaluation in S2.2 does.
