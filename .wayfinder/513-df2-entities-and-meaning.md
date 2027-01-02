---
id: "513"
title: Business entities and column meaning
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "500"
blocked_by: ["502", "507", "509"]
---

## Question

What does DataFoundry claim about meaning, and how does a person check it?

- The smallest useful claim: "these tables describe one entity", "this column holds an order date", or both.
- It builds on the Roles that exist (lookup, junction, fact, history, entity), which are rules. Does it extend them or stand beside them?
- Method: rules and statistics first. If a language model proposes a name, rule 4 (checked before use), rule 6 (an evaluation suite) and rule 11 (works without it) apply, and the grouping itself must not need the model.
- Each claim carries Evidence, rivals, a confidence and an undecided tier, as Keys and Relationships do. What counts as Evidence for a meaning?
- How a Verdict on an entity works when a later snapshot adds a table.
- Settled by [What fits in Phases 0 to 2](507-df2-scope-and-budget.md): rules only, 30 hours, built after the first trial. The trial may show that the hours belong elsewhere.
- Settled by [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md): an entity or a meaning enters only as a claim with Evidence that a Verdict can judge. A hand-written description is refused.

Needs the maintainer's decision: what is claimed, and the model's part.

## Waits for

- [Prior art for inferring business entities, column meaning and sensitive columns](502-df2-semantic-discovery-prior-art.md)
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md)
- [What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md)

## Resolution

Decided by the maintainer on 2027-01-02, who took the recommendation made for this ticket as it stood.

- **Entities come first:** the claim is that a set of tables describes one business entity. Column meaning waits.
- **Rules only.** No model takes part (ticket 507).
- It is built after the first trial, which may show that the hours belong elsewhere (ticket 507).

Left for the build, and for [How Phase 2 is evaluated](518-df2-evaluation.md): what counts as Evidence, and how a Verdict holds when a later snapshot adds a table.
