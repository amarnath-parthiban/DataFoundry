---
id: "209"
title: Pipeline Autopsy interface and persistence
labels: [wayfinder:grilling]
status: open
assignee:
parent: "200"
blocked_by: ["204", "205"]
---

## Question

How is Pipeline Autopsy used, and what does it store? Decide:

- CLI commands and their outputs, the offline report, and the demo.
- Tables for migration `0004` (applied only on request), with append-only events and immutable investigations (rule 10), including Narrations and their ModelInvocations (ticket 208).
- What is never stored or logged.
