---
id: "216"
title: Calibrated confidence for Suspects (#78)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

Status: decided 2026-12-06 (see Resolution). Drafted 2026-12-06 from issue #78.

## Question

Can a Suspect's score be turned into a calibrated probability that it is the root cause, and is there enough labelled data to do it honestly?

## The problem

A Suspect's score is `min(|z|/10, 1)` times a discount, hand-set and recorded ([ticket 210](210-pa-ranking-method.md)). It ranks; it is not a probability ([ticket 203](203-pa-mvp-scope.md)). A reader cannot tell whether a score of 0.6 means "right 6 times in 10". The issue defers calibration until the benchmark is large enough.

## What exists now

- The benchmark has 21 Failure scenarios x 2 magnitudes x 3 seeds = 126 cases, plus healthy controls ([ticket 211](211-pa-symptom-first-cases.md), `evaluation/simulator.py`). A separate held-out set of 126 cases (seeds 301-303) exists for narration ([ticket 213](213-pa-narration-holdout.md)); the ranking holdout is sealed ([ticket 206](206-pa-evaluation.md)).
- Ground truth is one node per case, so each ranked Suspect can be labelled "is the injected node" or not, giving several labelled Suspects per case.
- The evaluation reports AC@k, false positives, evidence coverage and latency (`evaluation/harness.py`), not calibration. Ticket 211 shows the naive earliest-anomaly baseline reaching AC@1 1.00 on the original scenarios, so the ranker is close to ceiling on its own benchmark.
- Schema Archaeologist fits and reports calibration (ECE) on five benchmark databases with leave-one-database-out. That is the pattern the issue cites. The code is not shared (ticket 205: vocabulary shared, code not), and its model is learned from real databases, not simulated ones.
- Nothing in Pipeline Autopsy is fitted today. Fitting would break "hand-set, recorded, never fitted".

## Options

### A. Report calibration of the existing score, change nothing

Add reliability bins and ECE of "score vs. is the true root cause" over benchmark Suspects to `autopsy eval`. No new field on a Suspect. It tells the reader how far the score is from a probability.
- Cost: about 4-6 hours. Risk: low. Caveat: the cases are simulated, scenarios cluster (6 cases per scenario, one injected node each), and the score is near-saturated for true causes, so the curve will be steep and uninformative in the middle. The labelled data is thin where it matters (scores 0.3 to 0.9).

### B. Fit an isotonic or Platt mapping with leave-one-scenario-out

Fit score to probability on the benchmark, evaluate by leave-one-scenario-out, and store a `confidence` beside the score, with the mapping's version in the Investigation's config.
- Cost: about 12-18 hours. Risk: medium to high. A fit to simulator outputs describes the simulator. On a real pipeline the number would be misleading precisely because it looks authoritative. It also changes the Investigation's recorded config and needs an algorithm version bump (and a holdout rule, since fitting uses the benchmark seeds).

### C. Keep it deferred; say why in the docs

The honest position is that the benchmark is simulated, so a "calibrated" figure would be calibrated to the simulator. Document it and stop.
- Cost: under 1 hour.

## Recommendation

A, as a small research ticket, and only after the evaluation has headroom (see #85, ticket 220): calibration needs wrong rankings to calibrate against, and the benchmark has few. B should not be built until Pipeline Autopsy has real (external) incidents, which depend on #77 and which the issue itself treats as a precondition. Portfolio value is low to medium: ECE appears in Schema Archaeologist already, so repeating it adds little, unless the finding "the score is near-binary on the simulator" is itself reported.

## Questions for the maintainer

1. Is A (report only, no stored confidence) acceptable, or is a stored probability the goal?
2. Would a calibration fit on simulated data be acceptable if labelled as such, or never?
3. May fitting use the 126 benchmark cases, with the held-out sets kept sealed, or should calibration wait for more cases?
4. Should the unit be "is the top Suspect right" (one number per Investigation) or per Suspect?

## Resolution

Decided 2026-12-06: the maintainer accepted the Recommendation above as written.

- **Option A:** a report-only calibration study, built only after ticket 220 shows the evaluation has headroom. No stored confidence.
- **Option B waits** for real external incidents (#77).
- Open before building: questions 2, 3 and 4 (simulated fitting, which cases, the unit).
- **Build order across tickets 214-220** (issues): #85, #84, #76, #82, #78, #75, #83.

- **Answered by the maintainer on 2026-12-11:** Q2, a calibration fit on simulated data is acceptable, report-only and labelled as simulated. Q3, fitting uses the 126 benchmark cases, cross-validated leave-one-scenario-out, with the held-out sets sealed. Q4, the unit is "the top Suspect is right", one per Investigation, matching AC@1. No question is open.
