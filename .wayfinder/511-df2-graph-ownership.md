---
id: "511"
title: Where the Evidence Graph lives, and how modules use it
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "500"
blocked_by: ["509"]
---

## Question

Which code owns the graph, and how do the other modules read from it and add to it?

- Rules in force: shared packages never depend on modules (1), modules meet at `api` or events (2), code moves to `packages/` only when two modules need it, and Schema Archaeologist owns the catalog (ADR 0004).
- Options: it stays in Schema Archaeologist and grows; the contract's models move to a package and Schema Archaeologist fills them; or a new module owns it.
- May other modules write to it (Pipeline Autopsy's lineage, ContractBreaker's results), or do they only read?
- How a contract version changes without breaking a reader, as ADR 0020 already sets out.
- What import-linter must enforce.

Needs an ADR, which may amend ADR 0004 and ADR 0020.
- Settled by [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md): pipeline events stay in Pipeline Autopsy, pipelines and contracts wait for Phase 3, and `SchemaGraph` stays at version 1. So no other module has anything to write to it in Phases 0 to 2.

Needs the maintainer's decision: the owner, and whether other modules write.

## Waits for

- [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md)

## Resolution

Decided by the maintainer on 2027-01-02, who took the recommendation made for this ticket as it stood.

[ADR 0028](../docs/adr/0028-who-owns-the-evidence-graph-and-its-history.md) has the reasons.

- **Schema Archaeologist owns the Evidence Graph,** as it owns the catalog (ADR 0004).
- **Other modules only read it,** through Schema Archaeologist's `api`. The import contracts that hold today already enforce that.
- `SchemaGraph` stays at version 1 (ADR 0020).
