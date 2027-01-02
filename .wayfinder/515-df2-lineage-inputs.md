---
id: "515"
title: Lineage and dependencies in the graph
labels: [wayfinder:grilling]
status: open
assignee:
parent: "500"
blocked_by: ["504", "507", "509"]
---

## Question

Which dependencies does DataFoundry read, and how do they join the graph?

- Sources of lineage that need no new service: view definitions, dbt artifacts and OpenLineage events, which Pipeline Autopsy already ingests.
- Settled by [ticket 505](505-df2-first-user-and-workflow.md): the first workflow uses view definitions only. Are the other two in Phase 2 at all?
- Pipeline Autopsy keeps its own Lineage datasets and LineageEdges. What makes one of them the same thing as a DataAsset, and who decides when names do not match?
- Table level or column level for the first version.
- Whether "what depends on this table" is part of Phase 2, or waits for the impact analysis of Phase 3.
- Settled by [What fits in Phases 0 to 2](507-df2-scope-and-budget.md): dbt and OpenLineage inputs wait for Phase 3, and view definitions are first on the stretch list. What is left is the level, and how views join the graph.
- Settled by [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md): a view's definition is declared by the source. dbt and OpenLineage facts would be `imported`, a third origin.

Needs the maintainer's decision: the first inputs, and the level.

## Waits for

- [Connector interfaces, and where lineage can be read for free](504-df2-connector-and-lineage-inputs.md)
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md)
- [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md)
