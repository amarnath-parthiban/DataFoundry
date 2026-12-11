---
id: "404"
title: The IR, its operations and its types
labels: [wayfinder:grilling]
status: open
assignee:
parent: "400"
blocked_by: ["401", "403"]
---

## Question

What is the intermediate representation? Decide:

- The operations: the brief asks for 10–15. Which ones (read, filter, join, aggregate, derive a column, sort, limit, validate, export, ask for approval, …), and what each takes and returns.
- The type system: table types with column names and types, read from the source's snapshot; scalar types; what a type error is (an unknown column, a join on incompatible types, an aggregate of a text column), and whether it is found before anything runs.
- The shape of a workflow: a straight sequence, or a graph (a DAG of operations), and how one operation names another's output.
- How the IR is versioned, stored and shown, so a stored workflow still reads after the IR changes (ticket 010's `schema_version` rule).
- The vocabulary: whether Pipeline Autopsy's Workflow and Job apply, or Intent Compiler needs its own terms (Intent, IR, Operation, Plan). Recorded in `GLOSSARY.md`.

Needs the maintainer's decision: the operation set.
