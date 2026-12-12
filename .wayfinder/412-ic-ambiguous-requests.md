---
id: "412"
title: Clarifying ambiguous Requests
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "400"
blocked_by: ["405", "409"]
---

## Question

Issue #188. In the MVP the model refuses an ambiguous Request with `ambiguous` and one sentence (ticket 405). Should it ask a follow-up question or offer candidate Plans instead?

## Resolution

Decided by the maintainer on 2026-12-11.

- **Not before the front end meets ticket 409's pass bar.** `qwen3:8b` with prompt version 1 misses it (outcome 0.68 development, 0.67 holdout); the main path is fixed first.
- **When built: at most 3 candidate Intents,** each validated and shown as a Plan for the person to pick. No follow-up question: that needs stored dialogue state and simulated replies in the evaluation.
- **Evaluation:** 10 development and 5 holdout cases, each labelled ambiguous with its acceptable readings, in a new case-file version.
