---
id: "017"
title: Learning from Verdicts without leaking evaluation data
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["008", "010", "011"]
---

## Question

Verdicts are recorded, carried to later runs of the same DataSource and shown in the report, but they never change a score ([Persistence of snapshots, runs and results](010-persistence.md)). Every accept or reject is a labelled example the model ignores (issue #47). Should Verdicts change scores: by recalibrating the source they were made on, or by folding them into the shipped model at the next release? How does evaluation stay honest, so that a benchmark's Verdicts never reach the fold model that scores it ([Which model the demo analyzes Pagila with](011-demo-model-leakage.md))? And what should a rejected claim do: suppress re-selection, lower its confidence, or only stay labelled?

## Resolution

Decided by the maintainer on 2026-12-05, on #47. Inputs: [Schema Archaeologist evaluation](008-sa-evaluation.md), [Persistence of snapshots, runs and results](010-persistence.md), [Which model the demo analyzes Pagila with](011-demo-model-leakage.md).

- **Experiment first.** Before any product change, an offline experiment simulates Verdicts from ground truth on a fraction of each benchmark's claims (10%, 25% and 50%), recalibrates, and measures ECE and recall on the remaining claims. It runs leave-one-database-out, so a benchmark's Verdicts never reach the fold model that scores it.
- **Per source, if adopted.** If Verdicts change scores, they recalibrate the scores of the DataSource they were made on. They are never folded into the shipped model, so the shipped and fold models stay trained on ground truth only, and no Verdict can reach an evaluation.
- **A rejected claim** is not selected again in later runs of the same DataSource, and its confidence is lowered.

## Experiment

`scripts/verdict_recalibration.py`, described with its numbers in [Evaluation strategy](../docs/EVALUATION_STRATEGY.md#experiment-recalibration-from-verdicts-issue-47). Its report is `reports/experiments/verdict-recalibration-sqlite.json`.

- **Design:** each database is scored by its fold model. Verdicts are simulated only on the claims that fold model's run selects, since a person can only judge what a report shows. True and undeclared-but-valid claims are accepted, and the rest are rejected. Four arms are compared on what got no Verdict: the fold model alone, rejected claims suppressed, suppression plus a per-source shift of the logit, and suppression plus per-source Platt scaling. The recalibrations are fit by maximum a posteriori with a standard normal prior centred on no change. The script asserts that no fold model was trained on the database it scores.
- **Run on 2026-12-05:** PostgreSQL was not reachable, so only Chinook, TPC-H and Northwind's cached SQLite copy ran, leave-one-database-out among the three, with 20 seeds per fraction.
- **Outcome:**
  - The fold models selected no false claim on these databases, so every simulated Verdict was an accept, and suppression never applied.
  - The recalibrations moved little: a mean shift of at most 0.10 on the logit, and a mean slope of at most 1.19. No seed of any arm changed a selection, so recall and precision on the rest were unchanged.
  - Platt scaling lowered Relationship ECE over the remaining claims from 0.017 to 0.009 at 50% judged, and over the remaining candidates from 0.0170 to 0.0149. It made Key log loss worse. The shift did the opposite.
  - Recall cannot come from Verdicts on shown claims. A per-source recalibration keeps the candidates' order, so it recovers a miss only by moving it across 0.5. The missed Relationships either were never candidates, scored far below 0.5 (0.017, 0.035), or scored above 0.5 and lost in joint selection. Chinook's 0.382 is the only one near the threshold.
  - A one-off check, not in the report: one rejected true Relationship on Chinook gave a Platt slope of 0.42, which dropped another true Relationship. With a handful of Verdicts, a two-parameter fit is fragile.

## Recommendation

- **Build the rejection behaviour.** It needs no model and cannot leak, and the maintainer has decided it. The simplest form does both parts at once: in later runs of its DataSource, a rejected subject's confidence is lowered below the selection threshold before selection. It is then never selected, a rival can win instead, and it still shows, with its lowered confidence, among the winner's rivals in Evidence. A rejected Key also takes out the Relationships that reference it.
- **Do not adopt per-source recalibration yet.** On the three databases that ran, it changes no selection, and it moves calibration by less than 0.01, with the direction depending on the kind. Decide after the five-database PostgreSQL run. Adopt it only if, at 25% judged, it lowers the mean per-database log loss on the remaining Relationship candidates (the criterion used for model variants) and does not lower pooled Relationship F1 on the remaining claims. If it is adopted, prefer the one-parameter shift unless Platt clearly wins, because a two-parameter fit on a few Verdicts is fragile.
- **Recall needs features and training data, not Verdicts.** This agrees with [Recall research](../docs/EVALUATION_STRATEGY.md#recall-research-issue-36).

## Follow-up (not built here)

1. `analyze` reads the DataSource's latest Verdicts by `subject_key` (`verdicts_for` already finds them) and suppresses rejected subjects before selection. The run config records the IDs of the Verdicts that shaped it, and the report shows them. Decide how far a rejection lowers the confidence shown.
2. Update what says Verdicts never change scores: ticket 010's Verdicts line, the Verdict entry in `GLOSSARY.md`, `README.md`, the `verdict` command's help, the docstrings of `domain/verdicts.py` and `application/verdicts.py`, and the "Verdicts never change scores" check in `scripts/verify.py`, which becomes "a rejected claim is not selected again".
3. `eval` keeps using in-memory repositories with no Verdicts, and a test proves a stored Verdict never reaches a fold model or the shipped model.
4. If the PostgreSQL run supports it, a per-source calibrator is fit at `analyze` time from the DataSource's Verdicts, and its slope, shift and Verdict IDs are stored in the run's config. The shipped model is never refit on Verdicts.
5. The maintainer runs the experiment on PostgreSQL: `uv run python scripts/verdict_recalibration.py reports/experiments/verdict-recalibration-postgresql.json` with `DATAFOUNDRY_BENCHMARK_DATABASE_URL` set.

## PostgreSQL run (2026-12-06)

All five databases, leave-one-database-out, 20 seeds per fraction: `reports/experiments/verdict-recalibration-postgresql.json`. At 25% judged:

| Arm | Pooled Relationship F1 | Mean per-database Relationship log loss |
|---|---|---|
| fold model | 0.839 | 0.0697 |
| suppress | 0.840 | 0.0697 |
| shift | 0.868 | 0.0722 |
| platt | 0.855 | 0.0773 |

**Per-source recalibration is not adopted** (follow-up 4 is dropped): both fits raise the mean per-database log loss, which the rule above requires them to lower. Shift raises pooled F1 through the selection changes it causes, but the criterion is calibration, and a few Verdicts make it worse. Rejection suppression (follow-ups 1-3) stands as recommended.

## Build decisions (2026-12-06)

The maintainer approved building follow-ups 1-3 and decided their open points:

- **Confidence:** a rejected claim's confidence is set just below the selection threshold of its kind (`min_key_confidence` or `min_relationship_confidence`), so it is never selected. The report shows the original score beside the lowered one.
- **Latest Verdict wins:** an accept made after a reject on the same subject undoes the suppression. `verdicts_for` already returns the latest Verdict per subject.
- **A rejected Key also takes out the Relationships that reference it** in later runs of the same DataSource.
- Follow-up 4 (per-source recalibration) is dropped, as recorded above.

## Built (2026-12-06, issue #152)

Follow-ups 1-3 are built. `analyze` lowers each candidate whose latest Verdict in the DataSource is a reject to the largest float below its kind's threshold, after scoring and before selection; a candidate already that low is left alone. A Verdict counts only for a candidate with exactly the names of the claim it was made on, because a `subject_key` joins names unescaped (a column named `a, b` shares one with the Key `(a, b)`). The run config's `verdict_ids` lists the Verdicts that lowered a candidate (older runs load with none), and `run.completed` carries their count as `verdicts_applied`. A Rival keeps the model's score as `original_confidence`, and `run.html` shows it beside the lowered one, and, in the run facts, each applied Verdict's ID with who decided it and when. The scoring model, `eval` and the algorithm version are unchanged.
