---
id: "517"
title: How the map of an inherited database looks
labels: [wayfinder:prototype]
status: open
assignee:
parent: "500"
blocked_by: ["505", "509"]
---

## Question

What does the first user see after connecting a source with a hundred tables or more?

Build a cheap, throwaway page to react to, over made-up or benchmark data:

- a picture of the whole source that stays readable at that size: by entity, by Role, or by search first;
- a claim with its Evidence and doubt, one step from the picture;
- the document they would send a colleague, which is the main result ([ticket 505](505-df2-first-user-and-workflow.md)): one offline HTML file with each table's purpose, Keys, joins, certainty and open questions;
- the order in which doubts are offered for review.

The page's security rules stay: local only, no outside script or font, names from sources shown as text.
- Settled by [What fits in Phases 0 to 2](507-df2-scope-and-budget.md): the document comes first, and its first version uses only today's results. The interactive map is last on the stretch list.

Needs the maintainer's reaction to the prototype.

## Waits for

- [The first user and the first workflow](505-df2-first-user-and-workflow.md)
- [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md)
