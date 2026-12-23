# 02. Current state audit

Audited commit: `d619067`. Evidence labels are defined in [01](01_REPOSITORY_RECONNAISSANCE.md). This document is the canonical source for findings `F-01` to `F-30`; the other documents refer to them by ID.

## Verdict

DataFoundry's engineering foundations are strong for a project of this size and age: strict types, enforced module boundaries, append-only records, sealed holdouts and published misses. No critical defect was found. Nothing seen in this audit loses data, writes to a source, or exposes a credential.

The weaknesses are of three kinds:

1. **Good results stop short of the person.** Evidence is computed and sent to the page but not shown (F-02). Near-miss claims are thrown away (F-03). Relationships do not reach the module that plans joins (F-04).
2. **Some measurements cannot answer the question they are used for.** Samples are too small to decide a pass bar (F-05), one bar passes with a trivial scorer (F-08), and one benchmark is saturated because the project wrote both sides of it (F-07).
3. **The best-understood failures have a cause that has not been addressed.** ContractBreaker finds nearly every defect and then discards a third of them on replay (F-01). Data Mirage assigns links without looking at values (F-06).

## Findings register

Severity: **High** changes what a user gets or what a result means; **Medium** weakens reliability, privacy or trust; **Low** is upkeep. "New" means it was not found in the repository's documents during this audit.

| ID | Severity | Finding | Evidence | New? |
|---|---|---|---|---|
| F-01 | High | ContractBreaker's misses come from replay, not detection | Verified | New |
| F-02 | High | The Review page asks for a Verdict without showing Evidence | Verified | New |
| F-03 | High | Near-miss claims are discarded and never shown | Verified | New |
| F-04 | High | Relationships never reach Intent Compiler | Verified | New |
| F-05 | High | Several pass bars cannot be decided at the current sample sizes | Verified | New |
| F-06 | High | Data Mirage links rows without regard to their values | Verified | Symptom documented |
| F-07 | High | Pipeline Autopsy's evaluation is circular and saturated | Verified, Documented | Partly documented |
| F-08 | Medium | The calibration bar passes with a scorer that always answers zero | Verified | New |
| F-09 | Medium | The weekly mutation gate for Schema Archaeologist scores no mutants | Verified | Documented |
| F-10 | Medium | Builds between releases record the released version | Verified | Documented |
| F-11 | Medium | Search caps and probe failures are silent | Verified | New |
| F-12 | Medium | A live source is not read at one moment | Verified code, Inferred effect | New |
| F-13 | Medium | Pipeline Autopsy's healthy baseline can include bad runs, and has no window | Verified | New |
| F-14 | Medium | The rare-copy criterion has no effect-size margin | Verified | New |
| F-15 | Medium | ContractBreaker's own checks find 3 of 9 cases, in four times the allowed time | Documented | Documented |
| F-16 | Medium | The Schemathesis subprocess inherits the whole environment | Verified | New |
| F-17 | Medium | Real values are kept in append-only state with no way to purge them | Verified | Documented |
| F-18 | Medium | MySQL connections prefer TLS but do not verify the certificate | Documented | Documented |
| F-19 | Medium | The modules sit side by side more than they form one product | Verified | Partly documented |
| F-20 | Medium | Data Mirage holds whole tables as Python values | Documented | Documented |
| F-21 | Medium | The web page has no tests | Verified | New |
| F-22 | Medium | Intent Compiler can approve a wrong result with no warning | Documented, Inferred | Partly documented |
| F-23 | Low | Several documents contradict the code | Verified | Partly documented |
| F-24 | Low | List endpoints read everything to count it | Verified | Documented in code |
| F-25 | Low | Local storage grows without limit or report | Verified | Partly documented |
| F-26 | Low | A few files are too large to change comfortably | Verified | New |
| F-27 | Low | Some Violations are dropped without a trace | Verified | Documented in code |
| F-28 | Low | Two migrations have been applied nowhere | Documented | Documented |
| F-29 | Low | Old branches and worktrees have piled up | Verified | New |
| F-30 | Low | The claim that Schemathesis ignores the seed is contradicted by the report | Verified | New |

## High findings

### F-01. ContractBreaker finds defects and then loses them on replay

- **Evidence.** In `reports/contract/v0.1.0/development/contract_evaluation.json`, ContractBreaker is credited with 35 of 54 cases (0.65, 95% interval 0.51 to 0.76). Of the 19 it is not credited with, 18 are labelled `not_reproducible` and one `not_detected`. Before the replay gate it had detected 53 of 54 (0.98).
- **Pattern.** Results reproduce either 0 of 3 times or 3 of 3 times: 33 results at 0/3 and 48 at 3/3, with nothing in between. Random flakiness would give some 1/3 and 2/3. This is dependence on state.
- **Cause (Inferred from code).** `_replayed` in `modules/contract_breaker/src/contract_breaker/application/run.py` replays each failure against the same service just after about a thousand requests changed it. The crash file holds only the failing request and its parents, not the earlier requests that created the state.
- **Consequence.** The pass bar asks for 0.90. Better fuzzing cannot reach it; replay can.
- **Response.** S2.1 to S2.3 in [12](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md); design in [04](04_MODULE_CAPABILITY_REVIEW.md).

### F-02. Verdicts are asked for without Evidence

- **Evidence.** The page was rendered on real analyses of Chinook and Northwind. The Review table has four columns: Kind, Claim, Confidence, Verdict. It has no link, no expandable row and no Evidence. `GET /api/runs/{id}` returned 67 KB for Northwind, including each claim's features, contributions and rivals. The `Claim` type in `apps/web/src/main.tsx` leaves the Evidence out.
- **Order.** The queue opens with Findings at confidence 1.00. The two least certain Relationships, `employee_territories (territory_id)` and `orders (ship_via)` at 0.64, are far down the list with nothing to mark them.
- **Layout.** At 1,024 px the Reject button is cut off by the table's scroll area. It is fully visible at 375 and 1,440 px.
- **Consequence.** A Verdict suppresses a claim in every later run of the source (ticket 017). It is the one action the page offers, and the page does not give the grounds for it.
- **Response.** S1.2.

### F-03. Near-misses are thrown away

- **Evidence.** `select()` in `modules/schema_archaeologist/src/schema_archaeologist/domain/selection.py` skips a set of columns with `if not eligible: continue` when none of its candidates reaches the threshold. Rivals are kept only inside a winner's Evidence.
- **Size of the loss.** The published 0.2.0 calibration bins account for all 29 missed Relationships: 3 were never candidates, 11 scored under 0.1, 2 scored 0.1 to 0.2, 12 scored 0.2 to 0.5, and 1 scored above 0.5 and lost to a rival.
- **Opportunity.** Showing candidates from 0.2 to 0.5 for review would add at most 45 rows over five databases and surface up to 12 true Relationships. Recall among claims a person sees could reach at most 125 of 142 (0.88), against 113 (0.80) selected now. This changes no score and no selection.
- **Response.** S1.1.

### F-04. The flagship's main output does not reach the join planner

- **Evidence.** `TableInfo` in Intent Compiler's `validation/catalog.py` holds columns, Keys and Findings. `_judged` in `infrastructure/sources.py` reads accepted Keys and all Findings, and never looks at Relationships. The prompt lists columns and Keys.
- **Consequence.** The model has to guess joins that Schema Archaeologist already inferred, and the validator cannot say that a join follows no known Relationship. Two holdout cases gave a wrong result.
- **Response.** S1.3 and S3.1.

### F-05. Some pass bars cannot be decided

Wilson 95% intervals, recomputed from the published counts:

| Measure | Result | Interval | Bar | Decidable? |
|---|---|---|---|---|
| Schema Archaeologist, Relationship recall | 113/142 = 0.80 | 0.72 to 0.85 | 0.85 | Barely: the bar is at the upper end |
| Schema Archaeologist, Key recall | 98/119 = 0.82 | 0.75 to 0.88 | 0.85 | No |
| Intent Compiler holdout, outcome | 10/15 = 0.67 | 0.42 to 0.85 | 0.70 | No |
| Intent Compiler holdout, execution match | 5/11 = 0.45 | 0.21 to 0.72 | 0.60 | No |
| ContractBreaker own checks | 3/9 = 0.33 | 0.12 to 0.65 | all | Yes: a miss |

The true position is worse than these intervals suggest, because cases are not independent. AdventureWorks supplies 90 of the 142 Relationships. ContractBreaker's 54 cases are 18 defects run three times. Pipeline Autopsy's 126 cases come from 21 scenarios.

A bar that falls inside the interval is neither passed nor failed. The project publishes the point value as a miss, which is honest but reads as more certain than it is. The policy is in [08](08_EVALUATION_TESTING_AND_QUALITY.md).

### F-06. Data Mirage links rows without looking at their values

- **Evidence.** In `modules/data_mirage/src/data_mirage/domain/generation.py`, `_drive` shuffles children-per-parent counts with `rng.permutation`, and `_link_others` assigns the remaining links, before and independently of column values. Any dependence between a parent's values and its children's is lost by construction.
- **Symptoms already documented.** Up to 90% of some date pairs are out of order across a Relationship on AdventureWorks (issue #153). The similarity of Chinook's line price to its track price is 0.50, and 0.94 in a conditioned prototype. Fidelity across tables is measured but is not in the pass bar.
- **Relevance.** This is the common root of issue #153 and of the privacy side effect in pull request #224. [04](04_MODULE_CAPABILITY_REVIEW.md) proposes changing the link assignment instead of the values.

### F-07. Pipeline Autopsy is measured against its own mirror

- **Evidence.** There are six failure classes, one detector for each, and one simulator that emits the exact facets those detectors read. The 126 cases use one workflow. The result is 1.00.
- **Documented limit.** Ticket 212 states that without statistics facets only start offsets, schema changes and job errors can be detected, and calls this the common case for a real pipeline. No recorded events from a real Airflow run exist, only a hand-built fixture.
- **Consequence.** The score shows that the implementation matches its specification. It says nothing about diagnosing real incidents.
- **Response.** S0.9 and Stage 4.

## Medium findings

**F-08. The calibration bar is vacuous.** 139 of 3,729 scored candidates are true, a base rate of 0.037. A scorer that answers 0 for everything has an expected calibration error of 0.037 and passes the bar of 0.10. 3,501 candidates sit in the lowest bin. Among the 207 candidates from 0.1 to 0.9, where a reader relies on the number, the error is 0.075. The model is reasonably calibrated; the bar does not show it.

**F-09. A gate that measures nothing.** The weekly `mutmut (schema_archaeologist, 0.73)` job has failed three times in under a minute with `ZeroDivisionError`. The workflow means a run with no mutants to fail, and it does, but with an obscure message and no fix for three weeks. The cause (Verified on 2026-12-23 by running the tests from a copied folder: 3 failures, 2 errors) is `Path(__file__).parents[3]` in the module's `tests/test_run_diff.py:15` and `tests/test_holdout.py:63,79`, which points to the wrong folder when mutmut copies the tests. Data Mirage's job has no minimum.

**F-10. Runs record the wrong version.** `algorithm_version()` returns the package version. Twenty-two Schema Archaeologist and 25 Data Mirage commits since their tags still report the released number, so two runs with the same recorded version may have used different code.

**F-11. Silent limits.** Composite Key search stops at `max_composite_key_checks=200` and `max_composite_pairings=50` with nothing recorded. In `modules/schema_archaeologist/src/schema_archaeologist/infrastructure/probe.py`, lines 328, 356 and 390 turn a DuckDB error into "no result" with no log entry. The containment check does record the error's class. A user cannot tell "checked and absent" from "not checked".

**F-12. Tables are read at different moments.** Each table is copied by its own statement, with no transaction around them. On a source that is being written to, a child row can be read after its parent table was copied, and be reported as an orphan. Copies and benchmarks are not affected. The effect on a live source is inferred, not reproduced.

**F-13. "Healthy" means "finished".** `history()` in `pipeline_autopsy/infrastructure/repositories.py:59` takes every earlier run whose state is `COMPLETE`. A run that completed with bad data joins the baseline. There is no window, so very old behaviour counts as much as last week's, and no allowance for weekday patterns. Each run's events are loaded by a separate query.

**F-14. Significance without size.** The rare-copy test compares the measured rate with the upper Wilson bound of the natural rate. The bound tightens as rows increase, so at TPC-H scale factor 1 the run misses by 0.00013. A large source will always fail eventually on a difference that has no practical meaning.

**F-15. ContractBreaker's own checks and run time.** Its own checks find 3 of 9 development cases and 0 of 3 held-out ones. The development run took 500 s against a bar of 120 s, with 8 workers and about 3,945 s of case time.

**F-16. The subprocess sees everything.** `infrastructure/schemathesis_cli.py:285` passes `**os.environ` to Schemathesis. Database URLs and unrelated passwords set in the shell are visible to a process that loads hooks and talks to an untrusted service. No leak was found. The exposure is unnecessary.

**F-17. Real values with no exit.** Profiles store the minimum and maximum of real columns, and a Finding can hold up to ten sample values. The tables are append-only, and there is no redaction option and no delete command; the threat model says so. For a source with personal data, the only way to remove a value is to drop the database.

**F-18. MySQL TLS.** The connection prefers TLS and does not verify the server's certificate (`docs/THREAT_MODEL.md`, MySQL section). The document says so; the user is not warned when connecting to another host.

**F-19. Five tools, one name.** The page has no ContractBreaker tab and no evaluation results. Lists show raw identifiers with no links, although detail, diff and export endpoints exist. Suspect Verdicts exist only on the CLI. The architecture is coherent; the product is not yet.

**F-20. Memory.** Data Mirage peaked at 8,329 MB for 8.66 million rows, about 1 KB a row, and took 1,500 s, of which 543 s made and measured the baseline copy.

**F-21. The page is untested.** `apps/web/package.json` has `dev`, `build` and `preview` only. CI builds the page and never opens it. The server's side is well tested.

**F-22. Wrong but valid.** Intent Compiler 0.2.0 missed five holdout cases on outcome: four gave an invalid Intent, which a person notices, and one compiled a request it should have refused. Two more compiled and returned a wrong result. The person approving sees a Plan, not a comparison with the request, so these last three can pass review.

## Low findings

- **F-23.** `docs/ARCHITECTURE.md` counts three modules, thirteen tables and migrations to `0009`. ADR 0018 is "proposed" though its condition is met. `docs/THREAT_MODEL.md` says source rows are not read whole in one place and that tables are copied in another.
- **F-24.** `apps/api` reads every snapshot and every run's claims to count them, without paging. The code marks this with `shortcut:` comments.
- **F-25.** `~/.datafoundry/benchmarks` holds 15 GB, 11.7 GB of it one TPC-H file. Logs are never rotated (94 files, 3.2 MB). Demo folders stay in the temporary directory. No command reports or clears this.
- **F-26.** `apps/cli/.../main.py` has 1,672 lines, `generation.py` 1,123, the evaluation harness 1,057.
- **F-27.** A Violation whose request is missing from Schemathesis's report is skipped, with a comment but no count.
- **F-28.** Migrations `0010` and `0011` have run only in tests, so two modules have never stored a record in the maintainer's own database.
- **F-29.** About 130 local branches and 18 worktrees.
- **F-30.** ADR 0017 and the adapter's docstring say three seeds give identical runs. The published clean runs sent 967, 1,207 and 1,182 requests for seeds 0, 1 and 2, the same numbers for both tools, and detection differs by seed for 5 of 22 defects. The seed has an effect. This matters because it means three seeds do carry information.

## Assessment by area

| Area | State | Main evidence |
|---|---|---|
| Architecture | Strong. Boundaries are real and enforced. Shared contracts between modules are implicit | 20 contracts kept; F-04, F-19 |
| Domain model | Good. Glossary terms are used in code. A claim has only two outcomes, selected or absent | F-03 |
| Software quality | High. Strict types, small packages, few abstractions. 20 `shortcut:` comments state their limits | F-26 |
| Data architecture | Good. Immutable, traceable. Weak on retention and version identity | F-10, F-17, F-28 |
| Testing | Strong for Python, absent for the page, one gate broken | F-09, F-21 |
| Evaluation | The project's best habit, with fixable statistical problems | F-05, F-07, F-08, F-14 |
| Performance | Measured and acceptable for small and medium sources. Data Mirage is the limit | F-20 |
| Security | Thoughtful. Loopback only, strict content policy, read-only sources, no model-written SQL | F-16, F-18 |
| Privacy | Measured, unusually honest, not a guarantee. Source values in state need a policy | F-14, F-17 |
| Reliability | Good failure isolation; not enough said about partial work | F-11, F-12, F-27 |
| AI | Exemplary restraint. The model is optional, pinned and checked | F-04, F-22 |
| User experience | Clean and accessible basics, thin content | F-02, F-19 |
| Documentation | Deep, long, partly stale | F-23 |
| Developer experience | Fast static checks, a 5-minute test suite, useful hooks | F-29 |

## What should be preserved

These are working and are hard to regain once lost: deterministic cores; module boundaries checked by a tool; the evaluation habit of setting a bar before the result and publishing misses; read-only sources; Approval bound to a Plan's hash; append-only records; offline reports; and written reasons for rejected ideas. None of the recommendations in this folder weakens them.
