---
id: "507"
title: What fits in Phases 0 to 2
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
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

## Resolution

Decided by the maintainer on 2027-01-01.

- **What an hour means:** the maintainer's own time (deciding, reviewing, trying things), not the time an agent runs.
- **The plan is made to the low figure:** 10 hours a week for 26 weeks is 260 hours. 20% in reserve leaves 208 to plan. Time above 10 hours a week goes to the stretch list.
- **Every figure is a judgement.** No record of the hours past work took was found. The maintainer logs hours for each item, and the cut is made again after eight weeks of building, with the real figures.

**In, in build order:**

| Item | Hours |
| --- | --- |
| The remaining decision tickets of map 500 | 15 |
| DuckDB 2.0 upgrade (support for 1.5 ends in March 2027) | 5 |
| Measure a schema of 300 tables or more, and fix what breaks | 18 |
| State without a server | 30 |
| Leave out tables and columns, with a warning before the copy | 10 |
| The offline document, first from today's results | 25 |
| Conversations, and trials with real people | 15 |
| The Evidence Graph, with history | 25 |
| Business entities and each table's purpose, by rules | 30 |
| Sensitive columns, from names only | 10 |
| Labels and evaluation for the new claims | 25 |
| **Total** | **208** |

Conversations run beside everything else, so their place in the order is that of the first trial.

**Stretch, in order, started only when everything above is done:**

| Item | Hours |
| --- | --- |
| View definitions: which views use which tables | 15 |
| Relationship recall, from 0.80 towards its 0.85 bar | 30 |
| Schema changes over time, in the document | 20 |
| An interactive map in the page | 35 |
| **Total** | **100** |

- **View definitions move from in to stretch.** This amends [ticket 505](505-df2-first-user-and-workflow.md). Until they are built, the document cannot say which views a change to a table would break.
- **Recall:** the first version may go to a real person while Relationship recall is under its bar. The bar does not move and is reported as unmet, and the document says that joins may be missing. Ticket 505's test is that no wrong join is presented as certain, which a missed join does not break. A release still needs its own yes.
- **An early trial:** one person tries a plain document after about 100 hours, before the Evidence Graph and business entities are built. It shows Keys, joins, certainty and open questions, with today's Roles in place of each table's purpose. If people do not miss entities, the 65 hours for the graph, entities and sensitive columns can go elsewhere.

**Not in Phases 0 to 2:**

- New connectors, a reworked connector interface and links between two sources. The first workflow needs none of them. [The connector contract and the first new connectors](512-df2-connector-contract.md) is closed as out of scope.
- Lineage beyond view definitions, until Phase 3.
- Background execution, unless [Measure a schema of 300 tables](522-df2-measure-a-wide-schema.md) shows that one process is not enough. [Do long runs need a worker](516-df2-long-runs.md) then decides.
