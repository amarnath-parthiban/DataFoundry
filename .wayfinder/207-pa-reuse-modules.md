---
id: "207"
title: Reusing Schema Archaeologist and Data Mirage
labels: [wayfinder:grilling]
status: open
assignee:
parent: "200"
blocked_by: ["203"]
---

## Question

What does Pipeline Autopsy take from the first two modules, through their `api` only? Decide:

- Whether the benchmark's pipelines run on the benchmark databases, on Data Mirage copies, or both, and whether Data Mirage generates the failing data.
- Whether a Schema Archaeologist analysis is a pipeline step whose results (snapshot diffs, orphaned values, violated declarations) become Evidence.
- What, if anything, moves into `packages/`.
