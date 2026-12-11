---
id: "409"
title: Evaluation suite
labels: [wayfinder:grilling]
status: open
assignee:
parent: "400"
blocked_by: ["402", "403"]
---

## Question

How is Intent Compiler evaluated (rule 6)? Decide:

- The dataset: requests written in natural language over a fixed database, each with its expected IR and expected result; how many; who writes them and when (before the front end exists, so they are not fitted to it); versioned; and a sealed holdout run once per release (tickets 206 and 308).
- The metrics the brief names: IR validity, semantic accuracy (the IR means what was asked), execution correctness (the result matches), and unauthorized-action rejection (requests that must be refused or must ask for approval). Plus latency, and miss classes.
- What counts as a match: exact IR, equivalent IR, or the same result.
- The baselines: the written language alone as a ceiling (a person writes the workflow), and a plain text-to-SQL prompt to the same model, run read-only, as the cliché the brief contrasts with.
- The deterministic parts (parser, validation, compiler, runtime) tested without an LLM, and the LLM front end scored separately, locally only.
- Pass bars, version 1.

Needs the maintainer's decision: the pass bars.
