---
id: "518"
title: How Phase 2 is evaluated
labels: [wayfinder:grilling]
status: open
assignee:
parent: "500"
blocked_by: ["503", "513", "514", "515"]
---

## Question

What numbers decide whether discovery works, and on what data?

- New benchmarks from ticket 503's shortlist, which ones, and the download approval for each.
- Whether an answer key worked out from a GPL, AGPL or ODbL schema may be committed to this MIT repository, or is worked out at each run, as ticket 015 does for its holdout.
- Labels for entities, column meaning and sensitive columns: who writes them, and how a second opinion is taken, since no schema declares them.
- A metric, a simple baseline and a pass bar for each new claim kind, set before the first result.
- Which set is sealed, who writes it, and when it is opened.
- A real schema that cannot be shared: what the owner runs, what comes back, and how the result is reported without a pass bar.
- Time and load on the source, as well as accuracy.
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md) holds 25 hours for this. Relationship recall stays under its 0.85 bar for the first version and is reported as unmet.

Needs the maintainer's decision: every bar, every download, and the sealed set.

## Waits for

- [Larger and badly named schemas to evaluate on](503-df2-larger-schemas.md)
- [Business entities and column meaning](513-df2-entities-and-meaning.md)
- [Finding sensitive columns](514-df2-sensitive-columns.md)
- [Lineage and dependencies in the graph](515-df2-lineage-inputs.md)
