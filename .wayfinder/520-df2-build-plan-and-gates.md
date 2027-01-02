---
id: "520"
title: The build plan, and the gates for Phases 3 to 6
labels: [wayfinder:grilling]
status: open
assignee:
parent: "500"
blocked_by: ["508", "510", "511", "513", "514", "515", "516", "517", "518", "519", "521"]
---

## Question

Put the answers together into work that can start.

- Phases 0 to 2 as epics and GitHub issues, in dependency order, each with hours, acceptance criteria and its evaluation.
- The ADRs and migrations the tickets call for, in one list.
- What is cut first if the hours run out.
- For each later phase, one paragraph and the condition that opens it. The starting point is the table "Later phases" in map 500.

This ticket closes the map.
- The hours, the order, the stretch list and a second cut after eight weeks come from [What fits in Phases 0 to 2](507-df2-scope-and-budget.md).

Needs the maintainer's decision: the order, and each gate.

## Waits for

- [What happens to the four other modules, and to the unreleased work](508-df2-existing-modules-meanwhile.md)
- [History: what did we know, and when](510-df2-history-and-identity.md)
- [Where the Evidence Graph lives, and how modules use it](511-df2-graph-ownership.md)
- [Business entities and column meaning](513-df2-entities-and-meaning.md)
- [Finding sensitive columns](514-df2-sensitive-columns.md)
- [Lineage and dependencies in the graph](515-df2-lineage-inputs.md)
- [Do long runs need a worker](516-df2-long-runs.md)
- [How the map of an inherited database looks](517-df2-discovery-map-prototype.md)
- [How Phase 2 is evaluated](518-df2-evaluation.md)
- [What the project now says it is](519-df2-product-wording.md)
- [Keeping state without a server](521-df2-state-without-a-server.md)
