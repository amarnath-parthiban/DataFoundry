---
id: "506"
title: Talk to three to five data engineers
labels: [wayfinder:task]
status: open
assignee:
parent: "500"
blocked_by: ["505"]
---

## Question

A person's task. The maintainer arranges and holds the conversations; the agent prepares the questions and the demo steps, and writes up notes the maintainer supplies.

- Three to five people who match ticket 505's first user.
- Ask about the last undocumented database they met before showing anything.
- Ask whether they had only production, or also a backup, replica or test copy, and how many tables it had. [ticket 505](505-df2-first-user-and-workflow.md) assumed a copy and up to 300 tables.
- Then let them try `datafoundry demo`, and watch. This also gives the three outside readers that roadmap item S5.5 still waits for.
- Ask whether they could run it on a schema of their own, on their own machine, and share only scores or a list of wrong claims.
- The first trial of a plain document on someone's own database comes after about 100 hours of building ([What fits in Phases 0 to 2](507-df2-scope-and-budget.md)). Ask there whether they miss business entities: 65 hours depend on the answer.
- Ask in that trial whether they knew a join that DataFoundry missed and wanted to add it. The first version cannot record one ([What the Evidence Graph holds, and where it stops](509-df2-evidence-graph-contents.md)).
- The guide is ready: [docs/research/506-conversation-guide.md](../docs/research/506-conversation-guide.md) has who to ask, an invitation, the questions, the demo steps, what each answer would change, and the notes to keep. Nobody has been asked yet.

Record no name, employer, schema or data in this public repository: only the role, what they tried, and what failed.

It does not block the foundation work. At least one person trying DataFoundry on a real schema is the condition for starting Phase 3 (map 500).

## Waits for

- [The first user and the first workflow](505-df2-first-user-and-workflow.md)
