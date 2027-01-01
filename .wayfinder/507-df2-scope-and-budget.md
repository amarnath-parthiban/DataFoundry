---
id: "507"
title: What fits in Phases 0 to 2
labels: [wayfinder:grilling]
status: open
assignee:
parent: "500"
blocked_by: ["502", "504", "505"]
---

## Question

The budget is 10 to 15 hours a week for 26 weeks, about 260 to 390 hours, and 20% of it is kept in reserve as in ticket 001. What is in?

Candidates from the proposal for Phases 1 and 2:

- the Evidence Graph, with history;
- a connector interface, and new connectors;
- business entities and column meaning;
- sensitive columns;
- links between two sources;
- lineage and dependencies;
- schema changes over time, beyond today's `snapshot diff` and `run diff`;
- generated documentation;
- an interactive map in the page;
- background execution;
- state without a server, and leaving out tables and columns (both from [ticket 505](505-df2-first-user-and-workflow.md));
- better recall for Relationships, where 0.80 still misses the 0.85 bar.

[ticket 505](505-df2-first-user-and-workflow.md) found that the first workflow needs no new connector, no link between two sources, and no lineage beyond view definitions.

Decide for each: in, later, or not at all, with hours and the order. They do not all fit.

Needs the maintainer's decision: the cut, and the hours for each item.

## Waits for

- [Prior art for inferring business entities, column meaning and sensitive columns](502-df2-semantic-discovery-prior-art.md)
- [Connector interfaces, and where lineage can be read for free](504-df2-connector-and-lineage-inputs.md)
- [The first user and the first workflow](505-df2-first-user-and-workflow.md)
