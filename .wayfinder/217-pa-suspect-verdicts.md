---
id: "217"
title: Verdicts on Suspects (#82)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

Status: decided 2026-12-06 (see Resolution). Drafted 2026-12-06 from issue #82.

## Question

Should a person be able to accept or reject a Suspect? If so, what does a Verdict on a Suspect mean, and does it carry forward to later Investigations of the same Workflow? The issue left the second part open.

## The problem

In the MVP only the benchmark's ground truth judges a ranking ([ticket 205](205-pa-evidence-findings.md)). A real user cannot say "yes, that was the cause" or "no, wrong node". The system therefore learns nothing from a person, and nothing records whether its top Suspect was right outside the simulator.

## What exists now

- Schema Archaeologist's Verdict is an append-only record (migration `0002`, trigger-immutable): `claim_id`, `run_id`, `data_source_id`, `subject_key`, `decision` (accept or reject), `note`, `decided_by`, `decided_at`. The latest Verdict on a `subject_key` counts, and is shown on later Claims with the same key in the same data source (`GLOSSARY.md`, migration `0002`). A Verdict never changes the Claim or its confidence.
- Pipeline Autopsy has no equivalent. Its Suspects live inside `investigation.results` JSON (migration `0004`); a Suspect has no id of its own, only `rank` and `node` within an Investigation.
- A Suspect's identity across runs is natural: the Workflow (`namespace`), the node, and the failure class. There is no stored `subject_key`.
- Code is not shared across modules (ticket 205), so a Verdict table here would be Pipeline Autopsy's own.
- Rule 10: Investigations are immutable, so a Verdict must be a separate record.

## Options

### A. Verdicts as a separate append-only record, no carry-forward

A `suspect_verdict` table: `investigation_id`, `node`, `failure_class`, `decision`, `note`, `decided_by`, `decided_at`, trigger-immutable like `verdict`. `autopsy verdict <investigation> <node> accept|reject`. The report shows the latest Verdict on that Suspect of that Investigation only.
- Cost: about 6-9 hours (model, migration `0005`, repository, CLI, report badge, tests; the pattern exists in Schema Archaeologist). Risk: low.

### B. A, plus carry-forward by subject key

Add a `subject_key` of `namespace|node|failure_class`. The latest Verdict on that key is shown as "previously accepted/rejected on run X" on later Investigations of the same Workflow. The ranking is unchanged.
- Cost: about 10-14 hours. Risk: medium. A Suspect is a fact about one failed run, not a standing claim like an inferred foreign key. "Rejected: `join_sales` was not the cause" on Monday says nothing about Thursday, when a different failure hits the same node. The Schema Archaeologist rule fits Claims that describe persistent schema structure, not events.

### C. B, and the Verdict feeds ranking

A rejected node gets a discount, or an accepted one a boost, in later rankings.
- Cost: 20+ hours, with an evaluation. Risk: high. It breaks "nothing is fitted" and the reproducibility claim in ADR 0009 (rankings reproduce from stored events, config and algorithm version). It also needs a new simulated-feedback evaluation. Not recommended.

## Recommendation

A, with carry-forward answered as follows: Verdicts do not carry forward as decisions. If the maintainer wants some continuity, show earlier Verdicts on the same node and class as a read-only "history" line (a cheap form of B) while keeping the Suspect itself unjudged. The reason is the difference above: the Schema Archaeologist carry-forward is right because the thing judged persists; here each failure is new.

A stronger case for carry-forward exists only when a Verdict is about a recurring failure, which is exactly what an Incident groups (#76, ticket 215). So the better order is Incidents first, then Verdicts on the Incident's root cause.

Portfolio value: low to medium. It shows rule 10 applied to a second module, and gives a path toward real labelled data (which would unblock #78). A person-in-the-loop story is easy to demo in the report.

## Questions for the maintainer

1. Build Verdicts on Suspects at all before there are real external pipelines (#77, now supported by file ingest)?
2. Carry-forward: none (A), read-only history by Workflow, node and class (a light B), or as Schema Archaeologist does it (B)? Proposed: none, or history only.
3. Does a Verdict judge the Suspect ("this node was a cause") or the Investigation's top-1 ("the ranking was right")? Proposed: the Suspect, so rejecting rank 1 and accepting rank 2 is possible.
4. Should the benchmark's `autopsy eval` ever count Verdicts, or only ground truth? Proposed: only ground truth; Verdicts are for real runs.
5. Is the CLI enough, or must the report page have buttons (Schema Archaeologist's page is offline and read-only)?

## Resolution

Decided 2026-12-06: the maintainer accepted the Recommendation above as written.

- **Option A:** Verdicts on Suspects are a separate append-only record.
- **No carry-forward as a decision.** A later Investigation may show earlier Verdicts on the same node and class as a read-only history line; its Suspects stay unjudged.
- **Order:** after Incidents (ticket 215).
- The proposals in questions 3 and 4 are accepted: a Verdict judges a Suspect, and `autopsy eval` counts ground truth only. Open before building: questions 1 and 5.
- **Build order across tickets 214-220** (issues): #85, #84, #76, #82, #78, #75, #83.

- **Answered by the maintainer on 2026-12-11:** Q1, build it after Incidents without waiting for more external pipelines; Airflow file ingest (ticket 212) gives real runs a human check. Q5, the CLI only, mirroring `datafoundry verdict`; a post through `serve` may follow #70's Verdict endpoint later, and the offline report pages stay scriptless. No question is open.

**Amendment (2026-12-24, status: accepted by the maintainer on 2026-12-24, roadmap item S4.2):** an accepted Suspect says that its run failed, so later Investigations leave that run out of the healthy runs they compare with (ticket 210), and record it with the Investigation that holds the Verdict. Until now a Verdict had no effect on a later Investigation. This is not option C: no score, discount or threshold reads a Verdict, the Suspects of a later Investigation stay unjudged, and `autopsy eval` still never reads one. A later ranking can differ, because its healthy runs do. It stays reproducible (ADR 0009) from the healthy run ids it stores. The latest Verdict on a Suspect counts, so a reject brings the run back.
