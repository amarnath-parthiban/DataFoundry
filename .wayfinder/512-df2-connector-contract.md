---
id: "512"
title: The connector contract and the first new connectors
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "500"
blocked_by: ["504", "507", "509"]
---

## Question

What does every source promise, and which sources come next?

- Today two ports split the work: `SchemaReader` reads structure and `DataProbe` reads values through DuckDB, with `packages/source_access` attaching sources read-only (ADR 0006, ADR 0010). Is a connector a new interface, or those ports given a name and a list of capabilities?
- Which parts of the proposal's list are needed for one person's sources: capabilities, health check and read-only checks look likely; cursors, rate limits and checkpoints may not.
- Whether other people can add a connector without changing this repository. That is a plugin system, with a security question of its own.
- The first new connectors: only ones that can be tested at $0. Paid warehouses wait for a user who has one.

Needs the maintainer's decision: the first connectors, and outside plugins yes or no.

## Waits for

- [Connector interfaces, and where lineage can be read for free](504-df2-connector-and-lineage-inputs.md)
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md)
- [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md)

## Out of scope (2027-01-01)

Closed without an answer. [What fits in Phases 0 to 2](507-df2-scope-and-budget.md) leaves new connectors and a reworked connector interface out of Phases 0 to 2, because the first workflow needs neither. Ask again when a person's source cannot be read today. [Connector interfaces, and where lineage can be read for free](504-df2-connector-and-lineage-inputs.md) has the starting point.
