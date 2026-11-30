---
id: "105"
title: The SDV question
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: []
---

## Question

SDV is BSL 1.1, so it is optional, not core. Does it appear in the Data Mirage MVP at all? Decide:

- Not at all; an optional generator adapter installed only through an extra; or a comparison baseline used only by the evaluation suite.
- The same for synthcity (Apache-2.0, but heavy) and other generator libraries.
- If any is used: pinning, how CI runs without it, and the license note.

## Resolution

Grilled 2026-11-30.

- **No SDV in the MVP:** not installed, not an extra, not an evaluation baseline. synthcity stays out too (it pulls in torch).
- **Seam:** generators sit behind a `Generator` port, so a later ticket can add an adapter without touching the domain.
- **Baseline:** Data Mirage's own independent-marginals generator is the comparison baseline.
