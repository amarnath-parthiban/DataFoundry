---
id: "514"
title: Finding sensitive columns
labels: [wayfinder:grilling]
status: open
assignee:
parent: "500"
blocked_by: ["502", "507"]
---

## Question

How does DataFoundry say that a column probably holds personal or confidential data?

- Which classes: personal identifiers, contact details, financial, credentials, health. Fewer is better.
- What is stored: the class and counts, never a value. It must also work with `analyze --no-values`.
- Which error is worse. A missed column gives false comfort, so the wording must never say a source is free of sensitive data.
- Who uses it: the report only, or also Data Mirage (leave the column out of a copy), narration and exports.
- Settled by [ticket 505](505-df2-first-user-and-workflow.md): names only at first, used before the analysis to suggest which tables and columns to leave out of the temporary copy. How is that suggestion shown and confirmed?
- What `docs/THREAT_MODEL.md` must say.

Needs the maintainer's decision: the classes, and whether it only informs or also blocks.

## Waits for

- [Prior art for inferring business entities, column meaning and sensitive columns](502-df2-semantic-discovery-prior-art.md)
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md)
