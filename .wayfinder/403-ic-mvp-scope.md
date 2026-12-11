---
id: "403"
title: Intent Compiler MVP scope
labels: [wayfinder:grilling]
status: open
assignee:
parent: "400"
blocked_by: ["401", "402"]
---

## Question

What can an Intent Compiler MVP workflow do, and on what data? Fit it to a budget the maintainer sets (the earlier modules took about 50–130 hours; ContractBreaker's was about 60). Decide:

- The data a workflow reads: a DataSource Schema Archaeologist registered, a Data Mirage copy, files (CSV, Parquet), or a fixed demo database. Whether it may ever read a production source.
- What a workflow may produce: a result table, a report file, an export to a folder, a write to a database. Which of these are in the MVP and which wait.
- Whether the LLM front end is in the MVP at all, or the MVP is the written workflow language, IR, validation, planning and execution, with the LLM front end next (rule 11 makes the second path work on its own).
- The brief's example ("customers with overdue invoices, grouped by region, outstanding balances, validated, exported as a report") as the demo, or another one.
- What the brief's stretch (optimizing a plan: dropping redundant operations, reordering safe ones) means for the MVP: in, or a later issue.

Needs the maintainer's decision: the budget, the data a workflow may touch, and whether the LLM is in the MVP.
