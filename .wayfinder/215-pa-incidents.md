---
id: "215"
title: Incidents, grouping failures across runs (#76)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

Status: decided 2026-12-06 (see Resolution). Drafted 2026-12-06 from issue #76.

## Question

How are repeated or related failures across WorkflowRuns grouped into an Incident? The issue leaves two points open: is "connected failed assets within a time window" acceptable as the grouping rule, and what window?

## The problem

An Investigation covers exactly one failed WorkflowRun ([ticket 203](203-pa-mvp-scope.md)). If the same root cause fails four days in a row, or a failure in one Workflow shows up in another that reads its output, the user gets separate Investigations and must see the link themselves.

## What exists now

- Incident is deferred in the glossary ([ticket 005](005-domain-model.md), map 200): the module that needs it defines it. `GLOSSARY.md` has no Incident entry, and lists "incident" under _Avoid_ for Failure scenario.
- A WorkflowRun belongs to one Workflow (`namespace`), and the shipped pipeline is one Workflow (`datafoundry.autopsy.chinook`). Lineage datasets are named (`file://landing`, `duckdb://autopsy`), so a dataset can in principle appear in two Workflows' events.
- An Investigation stores ranked Suspects, each a node id with a failure class and `first_seen`. Investigations are immutable and linked to one `workflow_run`.
- Research ticket 202 found the grouping heuristic observability tools use: connected failed assets within a time window.
- The benchmark has one failing run per case, so no existing case exercises grouping. The simulator would need a multi-run or multi-Workflow scenario.

## Options

### A. Same Workflow, same top Suspect node and class, within N runs (or N days)

An Incident groups Investigations whose top Suspect has the same node and failure class, when their WorkflowRuns started within the window. A new Incident record references Investigation ids and is derived, not stored inside them.
- Cost: about 8-12 hours. Domain model, one table (migration `0005`), `autopsy incidents` command, report section, tests with a handcrafted series of failures.
- Risk: low. It works with the one Workflow we have. It does not group related failures across assets, which was the point of the issue.

### B. The issue's rule: connected failed assets within a window

Two failed WorkflowRuns join when a Suspect node of one is connected, along LineageEdges, to a Suspect node of the other (same dataset appears in both, or one reads what the other writes), and their failure times fall inside a window. Groups are the connected components.
- Cost: about 20-30 hours. It needs a second Workflow in the simulator (a downstream consumer of the reporting table) so cross-Workflow cases exist, a grouping evaluation (pair precision and recall against known groups), and a pass bar. Rule 6 applies only if an LLM is involved; here it is deterministic, but a new feature without an evaluation would be inconsistent with the rest of the module.
- Risk: medium. Windows are arbitrary and connected components chain (A joins B joins C although A and C are unrelated). A bad window merges unrelated incidents or splits one. A long window on a daily pipeline merges everything.

### C. Defer further

Keep one Investigation per failed run. Cheap, and nothing breaks. The cost is that a single-Workflow demo shows no Incident at all.

## Recommendation

A first, built so B is a later change of the grouping function only. With one Workflow, B cannot be demonstrated honestly without building a second Workflow. If B is wanted, it should come with the simulator work in the same ticket, so the grouping is scored against known groups.

On the open questions, as a proposal:
- **Is "connected failed assets within a window" acceptable?** Yes as the rule, with two limits: connection means a shared lineage dataset or a direct read edge, never "same namespace"; and the group is not transitive beyond one hop unless the maintainer wants it. This avoids chaining.
- **What window?** For daily pipelines, the window should be expressed in runs, not wall-clock: failures within 3 consecutive scheduled runs of each other. A wall-clock window depends on the schedule (a 4-hour late start on a daily pipeline is not "4 hours" of anything). If wall-clock is preferred, 48 hours is a defensible default for daily jobs, and it should be recorded in the Incident's config like the Investigation's thresholds.

Portfolio value: medium. It turns single-run reports into something a person on call recognises, but it needs a multi-Workflow story to look real.

## Questions for the maintainer

1. Accept "connected failed assets within a time window" as the rule? Chaining allowed or limited to one hop?
2. Window: 3 consecutive runs, a wall-clock figure (which?), or configurable with a recorded default?
3. Is a second simulated Workflow worth building, or is A enough?
4. Does an Incident have its own lifecycle (open, resolved), or is it a read-only grouping computed on demand? The latter keeps rule 10 simple.
5. May the glossary's "Avoid: incident" under Failure scenario stay, with Incident now meaning the group?

## Resolution

Decided 2026-12-06: the maintainer accepted the Recommendation above as written.

- **Option A first:** an Incident groups Investigations in one Workflow whose top Suspect has the same node and failure class, inside the window. The grouping function is written so option B is a later change of that function only.
- **Rule for B:** connected failed assets within a window, where connected means a shared lineage dataset or a direct read edge, never the same namespace, and grouping goes one hop, not transitively.
- **Window:** 3 consecutive scheduled runs. A wall-clock window, if ever used, defaults to 48 hours and is recorded in the Incident's config.
- Open before building: questions 3 (a second simulated Workflow), 4 (Incident lifecycle) and 5 (the glossary's _Avoid_ entry).
- **Build order across tickets 214-220** (issues): #85, #84, #76, #82, #78, #75, #83.

- **Answered by the maintainer on 2026-12-11:** Q3, no second simulated Workflow; option A groups within one Workflow. Q4, an Incident is a read-only grouping computed on demand, with no stored state or lifecycle; the window is shown with the result. Q5, `GLOSSARY.md` gets an Incident entry (the group), and Failure scenario's _Avoid_ note says a Failure scenario is not an Incident. No question is open.
