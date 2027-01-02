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
- To check on a real schema: on a made-up database of 104 tables, built for ticket 517, `analyze` found 120 of 173 built joins, and 2 of the 122 it selected were wrong. 13 of the 53 misses point to tables whose Key came out too wide. `sales_order` got `(order_id, customer_id)` at 0.94 in place of `order_id`, because the rule for association tables (`FeatureContext.association`) takes an `order_id` that lies inside another table's range of IDs for a reference. The schema is invented, so this is a lead and not a result.
- Ticket 505's test needs a line above which a join is shown as certain. Nothing sets one today. In the same made-up database, 83 of 122 joins score 0.8 or more, 1 scores 0.9 or more, and the 2 wrong ones score 0.52 and 0.65. Where the line goes has to be measured on real benchmarks.

Needs the maintainer's decision: every bar, every download, and the sealed set.

## Waits for

- [Larger and badly named schemas to evaluate on](503-df2-larger-schemas.md)
- [Business entities and column meaning](513-df2-entities-and-meaning.md)
- [Finding sensitive columns](514-df2-sensitive-columns.md)
- [Lineage and dependencies in the graph](515-df2-lineage-inputs.md)
