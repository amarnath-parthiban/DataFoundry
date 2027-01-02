---
id: "517"
title: How the map of an inherited database looks
labels: [wayfinder:prototype]
status: closed
assignee: Amarnath Parthiban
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

**The prototype is built, and the maintainer chose B, Lookup, as the document to send (2027-01-01).** The Resolution holds the rest. `prototype-517/document.html` is one offline page with three variants, switched with the bar at the bottom or `?variant=`. It shows a real `analyze` run of a made-up distributor database with 104 tables, and only what DataFoundry finds today. It is kept apart from `main`, on the branch `prototype/517-document`.

- **A, Letter:** read from top to bottom. The most used tables first, then numbered questions with room for an answer, then every table from A to Z.
- **B, Lookup:** find one table or column, and see its purpose, Key, joins, doubts and columns on one sheet.
- **C, Neighbourhoods:** eight pictures, each around one much-used table. It groups tables by a simple rule of its own, which ticket 513 would have to replace.

What building it showed:

- The reasons stored for undecided claims are written for the person who runs DataFoundry ("It scored 0.32, and a Relationship needs 0.50"). A colleague who gets the document needs other words.
- The document shows names and counts only. Minimum and maximum values are left out, because the file is meant to be sent.
- It calls a join "strong" from 0.8 up. That line is a guess (ticket 518).

## Waits for

- [The first user and the first workflow](505-df2-first-user-and-workflow.md)
- [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md)

## Resolution (2027-01-01)

Decided with the maintainer, who reacted to the prototype:

- **The document is B, Lookup.** One offline HTML file: find a table or column, and read its purpose, Key, joins, doubts and columns on one sheet.
- **It opens on a short overview:** the number of tables, joins and open questions, the eight most used tables, and a line saying that joins may be missing. Search and the list of tables stay beside it.
- **Open questions appear twice:** on their table's sheet, and in one list of all questions. The list is ordered by how many other tables use the table in question, most used first.
- **Reasons are in plain words,** such as "The values fit, but the column name does not match the table". Scores stay in the existing report.
- **No pictures in the first version.** They need a rule for grouping tables, which [Business entities and column meaning](513-df2-entities-and-meaning.md) would have to decide. The interactive map stays last on the stretch list.

Still open elsewhere: the line above which a join is shown as certain ([How Phase 2 is evaluated](518-df2-evaluation.md)). The prototype used 0.8, which is a guess. The prototype is throwaway code; the document is not built.
