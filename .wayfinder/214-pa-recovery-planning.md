---
id: "214"
title: Recovery planning and verification for an Investigation (#75)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

Status: decided 2026-12-06 (see Resolution). Drafted 2026-12-06 from issue #75.

## Question

Should an Investigation propose recovery steps from its top Suspect and verify them by rerunning the affected Jobs in the simulator? If so, how much of that is built?

## The problem

An Investigation ranks Suspects but proposes no fix. The original brief also asked for a recovery plan verified by rerunning the pipeline. [Ticket 203](203-pa-mvp-scope.md) put both out of the MVP.

## What exists now

- `investigate` reads one stored WorkflowRun and its healthy history and stores an immutable Investigation with ranked Suspects (`root_cause/ranking.py`, `application/investigate.py`). Rule 10 forbids changing it.
- Each Suspect has a failure class (six classes) and Evidence with observations, upstream states and `explained_by`.
- The simulator (`evaluation/simulator.py`) injects a failure through an `Injection` and runs the pipeline in DuckDB over Chinook. It can run a pipeline healthy. It has no "rerun one Job" entry point: `run_pipeline` runs the whole day, and the injection is part of the run's input.
- There is no store for anything derived from an Investigation except `narration`, which links to it by `investigation_id` (migration `0004`).

## Options

### A. Rule-based plan, no rerun

A table maps failure class to recovery steps ("late input: rerun `<job>` and everything downstream once the input lands"; "schema change: fix the mapping in `<job>`, then rerun it"). The plan is a list of steps naming Jobs from the lineage graph, computed from the top Suspect and its downstream nodes. It is stored as its own immutable `RecoveryPlan` linked to the Investigation.
- Cost: about 6-9 hours. A domain model, one table (migration `0005`), a CLI command, a report section, tests.
- Risk: low. It is deterministic and works without an LLM (rule 11). The weakness is that it is advice nobody checked, which is the part the brief wanted verified.

### B. Option A plus verification in the simulator

After A, "verify" reruns the plan's Jobs in the simulator with the injection removed, emits new events, ingests them as a new WorkflowRun, and investigates it: success means no Suspect at or above the 0.3 threshold. Both the plan and the outcome are stored, and the original Investigation is untouched.
- Cost: about 18-25 hours. The simulator needs partial reruns (rerun a Job subset against state left by the failed run, which today it does not keep), a way to remove one injection, and a verification record. Failure classes whose fix is not a rerun (a schema change needs a code fix) must be simulated as "the fix was applied", which is the simulator marking its own homework.
- Risk: medium. It can only show the simulator recovers when told to, so the result is close to circular. It must be reported as a demo, not as evidence the plans work on real pipelines.

### C. Do not build; keep it as a documented non-goal

Say in the README and `docs/ARCHITECTURE.md` that Pipeline Autopsy ranks and explains and does not repair. Close the issue as "won't do" or leave it open at P3.
- Cost: under 1 hour. Risk: none, but the brief's recovery idea is dropped.

## Recommendation

C for now, or A if the maintainer wants the module to end on a "what do I do next" answer. B is the expensive way to prove something the simulator cannot show. If A is built, the plan should be a recommendation read from the stored Investigation, never an action the platform takes: rule 9 and the permanent boundary against replacing an orchestrator (map 200, Out of scope) both argue against DataFoundry running anything on a real pipeline.

For the portfolio, A is a modest addition and B is mostly a demo trick. Neither raises the module's credibility as much as the evaluation work already done.

## Questions for the maintainer

1. Is advice without verification (A) enough, or is an unverified plan not worth building?
2. If B, is a simulator-only verification acceptable, labelled as a demo?
3. Should a plan ever name actions outside the lineage graph (fix the source mapping), or only Jobs to rerun?
4. Does recovery belong before or after Incidents (#76), where a plan could cover a group of failures?

## Resolution

Decided 2026-12-06: the maintainer accepted the Recommendation above as written.

- **Option C: defer.** No recovery plan is built now.
- If it is taken up later, it starts from option A: a plan is a recommendation read from the stored Investigation, never an action the platform takes (rule 9, map 200's boundary against replacing an orchestrator).
- **Build order across tickets 214-220** (issues): #85, #84, #76, #82, #78, #75, #83.

**Taken up on 2026-12-24.** The maintainer asked for all open issues to be worked on, #75 among them. It starts from option A, as decided above; option B stays out of scope, for the reasons given there.

- Question 3: a step may name a fix outside the lineage graph only in general words ("fix the mapping in this Job, then rerun it"). It names no source, column or value to change.
- Question 4: a plan covers one Investigation, not an Incident.
- As built: `datafoundry autopsy recovery-plan <investigation-id>` stores an immutable `RecoveryPlan` (migration `0016`), and the Investigation's report shows the latest one. A table in `root_cause/recovery.py` gives each failure class its step at the Suspect; every Job downstream follows in dependency order. A Suspect that is a source dataset is recovered at each Job that reads it. With no Suspect at or above the threshold, or none with a failure class, the plan has no steps and says why.
- The lineage is that of the failed WorkflowRun together with that of the last healthy one the Investigation compared. A failed Job names no output and the Jobs after it never start, so the failed run alone would leave out the Jobs that most need a rerun. Those steps say that the Job has no job run in the failed WorkflowRun.
- Every place that shows a plan says that nobody has checked it: the command, the page, and `"checked": false` in `investigation.json`.
