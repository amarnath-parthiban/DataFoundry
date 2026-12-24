# 08. Evaluation, testing and quality

This document is canonical for the statistics policy and the quality gates `G1` to `G10`. Current methods are Documented in [EVALUATION_STRATEGY.md](../EVALUATION_STRATEGY.md); the intervals below are Verified by recomputing them from published counts. **No bar, dataset or ground truth was changed by this audit**, and every change proposed here to a bar is MD-05.

## What is right already

Bars set before results. Splits by database rather than by row. Sealed holdouts opened once per release. Published misses. Baselines for every module. Dirty variants. Records of ideas that failed. These are rare and should be kept exactly.

## The two problems to fix

1. **Some numbers carry less information than they appear to** (F-05, F-08, F-14).
2. **Two benchmarks were written by the people being tested** (F-07 for Pipeline Autopsy; to a lesser degree ContractBreaker's injected defects).

## Statistics policy (Recommended)

### Report an interval and a decision

Every rate is published as count, total, point value and 95% Wilson interval, with one of three decisions:

| Decision | Rule |
|---|---|
| **Met** | The point value meets the bar, and the lower end of the interval is no more than a stated margin below it (provisionally 0.05) |
| **Missed** | The upper end of the interval is below the bar |
| **Undecided** | Anything else. Publish it, and say how many more cases would decide |

Applied to published results, for information only:

| Measure | Result, interval | Bar | Published as | Decision under this rule |
|---|---|---|---|---|
| Relationship recall | 0.796, 0.722 to 0.854 | 0.85 | Missed | Undecided, close to missed |
| Key recall | 0.824, 0.745 to 0.882 | 0.85 | Missed | Undecided |
| Intent outcome, holdout | 0.667, 0.417 to 0.848 | 0.70 | Missed | Undecided |
| Intent execution match, holdout | 0.455, 0.213 to 0.720 | 0.60 | Missed | Undecided |
| ContractBreaker detection, development | 0.648, 0.515 to 0.762 | 0.90 | Missed | Missed |

This must not become a way to soften a miss. Hence two rules: **"undecided" is never written as "met"**, and historical reports keep their published wording.

### Count independent units

Cases that share a cause are not independent. Give the interval on the unit that is:

| Module | Cases | Independent unit | Count |
|---|---|---|---|
| Schema Archaeologist | 142 Relationships | Database | 5 |
| Pipeline Autopsy | 126 | Scenario | 21 |
| ContractBreaker | 54 | Defect | 18 |
| Data Mirage | Many tables, 3 seeds | Database | 5 |
| Intent Compiler | 40 and 15 | Request | 40 and 15 |

With 21 of 21 scenarios right, the interval is 0.845 to 1.00, not 0.97 to 1.00. For Schema Archaeologist, always show results per database beside the pooled figure: AdventureWorks alone supplies 90 of 142.

### Choose the size before the test

Cases needed for a 95% interval of a given half-width:

| Expected rate | ±0.10 | ±0.05 | ±0.03 |
|---|---|---|---|
| 0.60 | 93 | 369 | 1,025 |
| 0.70 | 81 | 323 | 897 |
| 0.80 | 62 | 246 | 683 |
| 0.85 | 49 | 196 | 545 |

Intent Compiler's holdout of 15 cannot resolve a bar of 0.70. About 80 requests, of which about 90 should compile to resolve the 0.60 bar as well, is out of proportion for hand-written cases. **Recommended compromise:** 60 requests with at least 45 that compile, giving about ±0.12 and ±0.14, with the interval published.

### Make the calibration bar mean something

Keep the current error for continuity and add, as candidates for the bar:

- **Error among scores from 0.1 to 0.9,** where a reader relies on them. Today 0.075 over 207 candidates.
- **Brier skill** against always answering the base rate. A scorer that answers zero gets no credit.

### Separate effect from significance

For rare copies, require both that the excess is statistically above the natural rate and that it is larger than a margin set in advance (provisionally 0.001 to 0.005, to be chosen from the runs of a real-against-real split, before looking at new results). This is a change of a privacy bar and needs the maintainer. Until then, the SF1 result stands as a miss.

### More runs, not more decimals

Run anything with a random part with at least three seeds and give the range. Compare two methods on the same cases with a paired test (McNemar for right or wrong, a bootstrap over databases for rates).

## Holdouts

| Holdout | State | Rule |
|---|---|---|
| CTU Financial | Retired | May be read; never used for a claim |
| MusicBrainz | Sealed since 2026-12-05 | Opened once, at the next Schema Archaeologist release |
| Intent Compiler cases, version 2, 15 | Opened once, for 0.2.0 (version 1 was opened for 0.1.0) | A later prompt or model needs a new sealed set (S3.3); the project says so itself |
| ContractBreaker, 6 defects | Opened once, for 0.1.0 | This audit's proposals build on that result, so it is retired under ticket 015 once S2 begins (S2.5). Replaced on 2026-12-24 by version 2, six new defects, sealed and not opened (ticket 308) |
| Pipeline Autopsy, held-out seeds and magnitudes | Per ticket 206 | Same scenarios, so it tests stability, not generality |

**Governance.** One log, `docs/HOLDOUTS.md` (proposed), with a line for each opening: date, commit, reason, result, who approved. The existing rule stays: a holdout retires after the first scored evaluation that materially influences a change ([ticket 015](../../.wayfinder/015-holdout-rotation.md)). Whoever writes a sealed set does not work on the feature that week; for one person, write the cases before the change and commit only their hash. Intent Compiler 0.2.0 already did this well: an agent that had seen neither the prompt nor the development cases wrote the set, and its hash was committed first (Documented). Make that the standard for every module.

**This audit opened no holdout.** It read published result files only.

## Benchmarks

- **Schema Archaeologist.** Five databases have been used for months. Further tuning against them measures memory. New evidence needs new databases; the `employees` set (issue #214) needs a download (MD-07).
- **Data Mirage.** Add a real-against-real reference: split a source in two and measure one half against the other. It shows the best score possible and gives the privacy margin a basis.
- **Pipeline Autopsy.** Recorded runs (S4.1), a second workflow (S4.3), and more cases with a symptom before its cause.
- **ContractBreaker.** Count detection before and after replay apart, always. Had both been published, F-01 would have been obvious at once.
- **Intent Compiler.** A second schema in the holdout, since all cases use Northwind.

Label every result as `development`, `holdout`, `simulated` or `recorded`.

## Baselines

| Module | Baseline now | Add |
|---|---|---|
| Schema Archaeologist | Naming only, containment only | Nothing |
| Data Mirage | Independent marginals | Real against real |
| Pipeline Autopsy | Symptom, earliest anomaly, random | Nothing |
| ContractBreaker | Plain Schemathesis | Its result before replay, on the same runs |
| Intent Compiler | Text-to-SQL, same model | The same model answering in SQL, lifted (experiment) |

## Metrics for each module

Current values with their source are in [04](04_MODULE_CAPABILITY_REVIEW.md).

| Module | Leading measure | Guard that must not get worse |
|---|---|---|
| Schema Archaeologist | Recall among claims shown for review; rows shown per true claim | Precision among selected claims, 0.95 |
| Schema Archaeologist, Keys | Recall, with a second figure counting a smaller correct Key as found: 103/119 = 0.866 | The strict figure stays the bar |
| Data Mirage | Order violations and cross-table similarity | Every privacy measure; zero orphans |
| Pipeline Autopsy | Top 1 and top 3 on recorded runs | False positives on healthy runs, at most 0.10 |
| ContractBreaker | Detected and reproduced; length of the shortest history | No false positive on the clean service; time |
| Intent Compiler | Execution match on unseen requests | Wrong but accepted; unauthorized runs, always 0 |

## The test pyramid

| Level | Now | Change |
|---|---|---|
| Static: lint, types, boundaries | Strong | None |
| Unit and property | 922 tests pass here; Hypothesis used in domain code | Properties for tiering, journal order, link assignment |
| Integration with real databases | In CI on every change | None |
| Contract | Implicit | One stored example for each released version |
| End to end by CLI | `scripts/verify.py`, by hand | Run its database-free stages weekly in CI |
| Browser | **None** (F-21) | A small set, below |
| Evaluation | Weekly and per change | Publish intervals and decisions |
| Mutation | Weekly, one job broken | Repair first (S0.1) |

## Fourteen quality layers

| # | Layer | Answers | Where |
|---|---|---|---|
| 1 | Format and lint | Is it consistent? | Every change |
| 2 | Types | Do the parts fit? | Every change |
| 3 | Boundaries | Are modules apart? | Every change |
| 4 | Unit tests | Does each rule hold? | Every change |
| 5 | Property tests | Does it hold for inputs nobody chose? | Every change |
| 6 | Integration tests | Does it work with a real database? | Every change |
| 7 | Contract tests | Can old records still be read? | Every change, proposed |
| 8 | Migration tests | Does the schema match the code? | Every change |
| 9 | Security tests | Do the controls refuse? | Every change |
| 10 | Browser tests | Can a person use it? | Every change to the page, proposed |
| 11 | Mutation | Would the tests notice a mistake? | Weekly |
| 12 | Evaluation | Is the result good? | Weekly, and by release |
| 13 | Performance | Is it within its budget? | By release, on one named machine |
| 14 | Human review | Is it the right thing, and understandable? | Every change, and by release with a new reader |

## Mutation testing

1. Repair Schema Archaeologist's job: find the repository root by a marker file, not by counting parents.
2. Make "no mutants scored" fail with a sentence that says so. It fails today, through a division by zero.
3. Give Data Mirage a minimum from its latest score, rounded down.
4. Add one other rule-heavy domain, Intent Compiler's validation, once the first two are steady. Do not chase a higher score for its own sake.

## Testing the page

Keep it small. The page has no test today, so the first five are worth more than the next fifty.

1. Every tab renders with stored examples and no console error.
2. Evidence is visible when a Verdict can be given.
3. A Verdict is saved, shown and survives a reload.
4. No control is cut off at 375, 768, 1,024 and 1,440 px.
5. An accessibility scan finds nothing serious, light and dark.

These need a browser driver, a development dependency that the maintainer must accept (MD-11). Without it, a script using Node's own test runner can cover the pure functions, but not items 1 to 5.

## Reproducibility

Every published result names: commit, code version, dataset name and hash, configuration, seeds, machine, date, and the one command that repeats it. Most reports have most of these (Documented). The commit is missing between releases (F-10). A model result also names digest, prompt version and Ollama version, and is described as a record rather than as repeatable.

Once per release, repeat one published number from a clean checkout and note it.

## Quality gates

| Gate | Blocks | State |
|---|---|---|
| G1 Lint, format, types, boundaries | A merge | Exists |
| G2 Tests with real databases | A merge | Exists |
| G3 Migration drift | A merge | Exists |
| G4 Page builds | A merge | Exists |
| G5 Page tests | A merge that touches `apps/web` or `apps/api` | Proposed |
| G6 Contract examples load | A merge | Proposed |
| G7 Guard measures do not fall by more than their stated margin on the quick benchmarks | A merge that touches a scorer, generator or prompt | Proposed |
| G8 Mutation minimum | Nothing; opens an issue when the weekly run fails | Proposed |
| G9 Every bar has a decision, an interval and an evidence label | A release | Proposed |
| G10 Holdout opened once and logged | A release | Exists as practice |

A missed bar should **not** block a merge or a release. The present rule, publish the miss, is right: a bar that blocks tends to be moved. What G7 blocks is an unnoticed step backwards.

### Changes to CI (recommendations only)

- Open or update an issue when a weekly workflow fails. Three red weeks went by.
- Write each module's `EvaluationResult` as an artifact, and draw the summary from it.
- Run the database-free stages of `verify.py` weekly.
- Keep the check on each change under about ten minutes; move anything slower to the weekly run.

## Definition of done for an evaluation

1. The question, unit, size and bar were written down before the first run.
2. The size can decide the bar, or the document says that it cannot.
3. A trivial method was scored and does not pass.
4. A baseline and a ceiling are reported.
5. Results before and after every filter, such as replay, are reported.
6. Interval, decision, evidence label, seeds and commit are published.
7. The failures are classified, and the classes add up to the total.
8. The holdout was opened once, with approval, and logged.
