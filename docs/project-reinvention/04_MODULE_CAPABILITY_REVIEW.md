# 04. Module capability review

Each module is reviewed under the same eighteen headings. Numbers come from published reports or were recomputed from them; [01](01_REPOSITORY_RECONNAISSANCE.md) lists the sources. "Target design", "radical opportunities" and "milestones" are **Recommended**, never built.

| Module | In one line | Biggest gap | Next step |
|---|---|---|---|
| Schema Archaeologist | A careful, explainable join finder | Near-misses are discarded (F-03) | S1.1, S1.2 |
| Data Mirage | Valid synthetic copies with an honest audit | Links ignore values (F-06) | S3.4 |
| Pipeline Autopsy | A clear ranker tested on its own simulator | No real evidence (F-07) | S0.9, then S4.1 |
| ContractBreaker | Finds almost everything, proves two thirds | Replay without history (F-01) | S2.1 |
| Intent Compiler | A model kept behind a compiler | Joins are guessed (F-04) | S1.3, S3.1 |

---

## 1. Schema Archaeologist

**1. Original purpose.** Discover, profile and infer relationships in undocumented databases (Documented, [ticket 007](../../.wayfinder/007-sa-mvp-scope.md)).

**2. Actual purpose.** The same, plus the catalog that other modules read. It is the flagship in quality as well as in name.

**3. Users.** A data engineer facing an inherited database; the other modules through `api`.

**4. Workflows.** `source add`, `snapshot take`, `analyze`, `report`, `run diff`, `verdict`, `export`; the same through the local page, apart from starting an analysis.

**5. Architecture.** Domain, application and infrastructure layers with ports, enforced by import contracts. The model is a JSON file of logistic coefficients; scikit-learn is needed only for training.

**6. Algorithms.** Profile each column; find single and composite Key candidates; test containment exactly; score with logistic regression (12 features for Relationships, 10 for Keys); select one referenced Key per set of columns; reconcile with declared constraints; derive Findings and Roles by rules.

**7. Data structures.** `SchemaSnapshot`, `ColumnProfile`, and claims of four kinds (`key`, `relationship`, `finding`, `role`), each with versioned Evidence: features, contributions, rivals.

**8. Evaluation evidence.** Leave one database out, five databases, release 0.2.0:

| Measure | Value | 95% interval |
|---|---|---|
| Relationship precision | 0.950 | |
| Relationship recall | 113/142 = 0.796 | 0.722 to 0.854 |
| Key precision | 0.933 | |
| Key recall | 98/119 = 0.824 | 0.745 to 0.882 |
| Containment-only candidates holding the true answer | 139/142 = 0.979 | 0.940 to 0.993 |

The last row is the important one: the search is nearly complete, and **what is lost is lost in scoring and selection**.

**9. Weaknesses.** F-03, F-05, F-08, F-11, F-12.

**10. Performance.** TPC-H SF1 in 144 s on SQLite and 218 s on PostgreSQL. SF10 on SQLite within 30 minutes and 8 GB ([ticket 020](../../.wayfinder/020-sa-larger-databases.md)). SF10 on PostgreSQL was unmeasured at the audit; it takes 17.9 minutes (2026-12-24, issue #42).

**11. Security.** Read-only sessions; values never logged; minimum, maximum and sample values stored (F-17); MySQL certificate unverified (F-18).

**12. UX problems.** F-02. Findings, Keys, Relationships and Roles share one queue although they ask different questions of the reviewer.

**13. Redundant features.** None worth removing. Narration is optional and isolated. The Role labels are used by Data Mirage's scaling, so they stay.

**14. Missing features.** An undecided tier; coverage of the search (checked, capped, failed); a consistent read for live PostgreSQL; a note on a Verdict in the page.

**15. Radical opportunities.** See "Beyond the data" below.

**16. Target design.** Below.

**17. Milestones.** S0.5, S0.8, S1.1, S1.2, then S5 consistency work. **18. Definition of done, risks and dependencies.** At the end of this section.

### Failure taxonomy

All 29 missed Relationships and 21 missed Keys of 0.2.0 (causes Documented in [EVALUATION_STRATEGY.md](../EVALUATION_STRATEGY.md); the score split is Verified from the published bins):

| Class | Relationships | Keys | Is the information in the data? | Best response |
|---|---|---|---|---|
| Subtype table whose key has an inherited name | 10 | | Partly. Containment holds, the name misleads | Show as undecided; ask |
| Role names (`ship_to`, `manager`) | 8 | | Weakly, through names only | Show as undecided |
| Small tables, where chance containment is common | 4 | | No | Show as undecided, name the reason |
| One-to-one peers | 3 | | Direction is not in the data | Ask which side is the parent |
| Table with no rows | 3 | 2 | No | State "no data"; never guess |
| True option outscored by a rival, or unselected | 1 | 3 | Yes | Already visible as a rival |
| Entity plus date | | 7 | Partly; a smaller set may be unique by chance | Show as undecided |
| Declared Key wider than needed | | 5 | The smaller Key is also correct | Report a minimal-key measure |
| Parent plus line number, association tables | | 4 | Yes, mostly | Candidate for a feature, low priority |

| Score of missed Relationships | Never a candidate | Under 0.1 | 0.1 to 0.2 | 0.2 to 0.5 | 0.5 or more |
|---|---|---|---|---|---|
| Count | 3 | 11 | 2 | 12 | 1 |

### The information limit

Data shows inclusion, never intent. Three cases cannot be settled by any scorer reading values and names: which of two one-to-one tables is the parent, whether a small set of integers fits a table by meaning or by chance, and anything about an empty table. Expecting recall near 1.00 is therefore wrong, and tuning further against the same five databases would fit them rather than improve inference. **The remaining progress lies in asking the person well**, and in new kinds of evidence.

### Beyond the data

- **Query and view text (Speculative).** Joins written in views, saved queries or application SQL state intent directly. sqlglot is already a dependency of Intent Compiler. Read-only parsing of view definitions in the source would be the smallest version. It needs a ticket, since view text can hold sensitive literals.
- **Active review (Recommended later).** Order the queue by how much one answer settles, for example a parent table shared by several undecided claims.

### Target design

```mermaid
flowchart LR
  C["Candidates, with coverage counts"] --> S["Score, unchanged"]
  S --> T{"Tier"}
  T -->|"0.5 or more and best"| A["Selected"]
  T -->|"0.2 to 0.5, no winner for the columns"| B["Undecided"]
  T -->|"under 0.2"| D["Counted, not stored"]
  A --> R["Review with Evidence"]
  B --> R
  R --> V["Verdict"]
  V --> G["SchemaGraph v1"]
```

Rules: the scoring model, its threshold and the selected set do not change. An undecided claim is never exported, never used by another module, and never counted as selected. Accepting it makes it part of the reviewed graph from the next run on.

| Alternative considered | Why not |
|---|---|
| Lower the selection threshold | Trades 0.95 precision for noise in exports |
| Retrain on more features | `subtype_chain`, `peer_parent` and `temporal` were tried and not kept (Documented) |
| Name embeddings (#48), score recalibration from Verdicts (#47), leading-key targets (#40) | Measured and rejected; see "Rejected approaches" below |

**Definition of done.** Undecided claims appear with Evidence and a plain reason. Recall among shown claims is reported next to selected recall, with intervals. Selected precision and recall are unchanged on all five databases. Every cap or probe failure is counted on the run.

**Risks.** Review fatigue: bounded by the cap of ten extra rows per database on average. **Dependencies.** A migration or a versioned field for the tier (MD-08).

---

## 2. Data Mirage

**1. Original purpose.** Synthetic relational data with fidelity and privacy auditing ([ticket 101](../../.wayfinder/101-dm-mvp-scope.md)). **2. Actual purpose.** The same. Its audit is as valuable as its output.

**3. Users.** An engineer who needs a realistic copy for development, a demo or a test pipeline. **4. Workflows.** `generate`, `dataset report`, `dataset list`, `dataset diff`, `dataset eval`.

**5. Architecture.** A `Generator` port with a built-in copula, optional SDV and an experimental `dp` generator. Reads the source through Schema Archaeologist's `api`; writes SQLite, Parquet or a new PostgreSQL database.

**6. Algorithms.** Classify columns; fit marginals and one Gaussian copula per table; assign links by drawing and shuffling children-per-parent counts; generate; check integrity; measure fidelity against an independent-marginals baseline; audit distance to closest record, rare copies and an attack's success against a 20% holdout.

**7. Data structures.** The AnalysisRun's schema graph; tables as lists of Python values; an immutable dataset record with configuration, fidelity and risk.

**8. Evaluation evidence.** Five databases, three seeds, pass bar version 3. Zero orphans and key violations. Median column fidelity passes everywhere, but the median saturates: 0.997 against 0.996 for the baseline on TPC-H. AdventureWorks misses the rare-copy rate. SDV passed two databases where the built-in generator passed three of five.

**9. Weaknesses.** F-06, F-14, F-20.

**10. Performance.** SF1 (8.66 million rows): 1,500 s and 8.3 GB. Making and measuring the baseline takes 543 s of it. **11. Security and privacy.** Labels of common values are shown in reports (ADR 0008). No privacy guarantee is made, correctly.

**12. UX problems.** The record is a wall of numbers with no answer to "can I use this copy for my purpose?". The page lists datasets without a link to their report.

**13. Redundant features.** The `dp` generator is an experiment with a published conclusion (ADR 0013). It should stay behind its flag and receive no further work. SDV should remain optional.

**14. Missing features.** Dependence across a Relationship; date order across a Relationship; a per-purpose summary; an option to skip the baseline when a person only wants a copy.

**15. Radical opportunities.** Value-aware link assignment, below. **16. Target design.** Below. **17. Milestones.** S3.4, S3.5, S3.6. **18.** At the end.

### Pull request #224 and date order

**What it does.** The child table's copula is conditioned on the parent's date, so a child's date follows its parent's ([ADR 0016](../adr/0016-child-copula-conditioned-on-parent-dates.md), proposed).

**What was measured** (Documented by its author, not repeated here):

| Measure | Before | With #224 |
|---|---|---|
| AdventureWorks date pairs out of order | 48 to 49 pairs, up to 0.90 of rows | 0, 0 and 1 pair over three seeds, at 0.2 |
| TPC-H out of order | About 0.48 | 0 |
| AdventureWorks distance-to-closest-record share, bar 0.6 | Passes | **Misses on seed 1 (0.603) and seed 2 (0.721, `sales.specialofferproduct`)** |
| AdventureWorks median column fidelity | 0.99 | 0.97 |
| Rare-copy excess | 0.0025 | Up to 0.009 |
| Time | | About 7% more |

**Reading.** The fidelity gain is large and real. The privacy measure gets worse on one database, past the project's own bar. The author's stated likely cause is that links do not follow the parent's attributes. That is F-06: values are bent to fit links that were drawn blindly.

**Options.** This is MD-01.

| Option | For | Against |
|---|---|---|
| A. Merge and document the miss | Fixes the most visible defect today | Accepts a known privacy regression |
| **B. Hold ADR 0016 as proposed; prototype order-aware links first** | Addresses the cause; keeps the measured design in reserve | Delays the fix; the prototype may fail |
| C. Leave dates independent; document the violation rate | No risk | Copies stay visibly wrong for time-based work |
| D. Merge behind an option, off by default | Available to those who want it | A second generation path to keep and explain |

**Recommendation: B, with A or D as the fallback after the prototype is measured.** The branch should stay open and untouched.

### Order-aware links (unmeasured hypothesis)

Generate the child's own dates from its existing copula. Then choose which parent each child gets so that the order observed in the source holds, instead of shuffling at random. The number of children per parent is kept. No date is changed, so column distributions and within-table correlations are the same as today's by construction.

For one link and one ordered pair: sort parents by date, sort children by date, and give each child a random parent among those early enough that still have places. A feasible assignment exists when, at every date, enough places belong to earlier parents.

Known difficulties: a table with several parents may have no assignment that satisfies all; junction tables fix pairs, not single links; and a source where violations occur naturally must keep its natural rate. The prototype should cover single-parent dates first and report how many pairs it cannot handle.

**Acceptance is ADR 0016's own:** ordered pairs at or near the source's rate, and no bar newly missed on any of the five databases with three seeds. If distance to closest record worsens here too, the cause is not the copula, and that is worth knowing.

### Several objectives, not one score

A copy is judged on five separate questions. No weighted total should be made, because it would hide a privacy miss behind good fidelity.

| Objective | Measures now | Change proposed |
|---|---|---|
| Valid | Orphans, key violations, order violations | Add order violations to the bar once a fix lands |
| Alike, one column | Median column similarity | Report the tenth percentile too; the median is saturated |
| Alike, across columns | Pair similarity | Keep |
| Alike, across tables | Measured, outside the bar | Bring into the bar after S3.5 |
| Not a copy of anyone | Closest-record share, rare copies, attack | Judge the excess against a stated margin, not only significance (F-14) |

### Rejected approaches, confirmed

- **SDV as the default:** its licence and its results both argue against it (ADR 0007, ADR 0011).
- **"Parent date plus a sampled gap" and "repair only":** measured in the work on #153 and missed more bars.

**Definition of done.** Each dataset states what it is fit for and what it is not. Cross-table results have a bar. Peak memory and time are published for SF1.

**Risks.** Small real tables make privacy measures noisy; judge only above the existing row minimum. **Dependencies.** MD-01, MD-05.

---

## 3. Pipeline Autopsy

**1. Original purpose.** Evidence-backed ranking of root causes from OpenLineage events, with a model as commentator only (Documented). **2. Actual purpose.** A deterministic ranker with a convincing worked example on simulated failures.

**3. Users.** Someone on call for a batch pipeline that emits OpenLineage events. **4. Workflows.** `autopsy ingest`, `split`, `investigate`, `incidents`, `verdict`, `report`, `narrate`; `simulate` and `eval` for development.

**5. Architecture.** Ingestion, reconstruction, anomaly detection, root cause, recovery and evaluation folders; an `EventSource` port. **6. Algorithms.** Six detectors compare a run's measures with healthy runs by robust z-score. A node's score is its strongest observation, multiplied by 0.2 if an anomalous ancestor deviated earlier. Ties go to onset, then to topology. The constants are set by hand.

**7. Data structures.** WorkflowRun, ExecutionEvent, Investigation, Suspect, Evidence, and Incidents computed on demand.

**8. Evaluation evidence.** 126 simulated cases, 21 scenarios, two magnitudes, three seeds: 1.00, false positives within the bar. Counting scenarios, which are the independent units, the interval is 0.85 to 1.00.

**9. Weaknesses.** F-07, F-13. **10. Performance.** Within the bar of 5 s per Investigation on simulated runs; history is loaded one run at a time. **11. Security.** Event files are untrusted input and are validated. No row values are logged (ticket 209).

**12. UX problems.** At 1,024 px, two full identifiers fill the list and push the top Suspect and its class off-screen. Verdicts on Suspects are CLI only. **13. Redundant features.** Model re-ranking was rejected (ticket 220) and should not return without new cases. The planned confidence study (issue #78, ticket 216) has nothing to calibrate while accuracy is 1.00, which the ticket itself says.

**14. Missing features.** A real recording; a baseline window; exclusion of runs a person marked bad; retried tasks, which `reconstruct` refuses today (Documented in [ticket 212](../../.wayfinder/212-pa-external-sources.md)).

**15. Radical opportunities.** Let DataFoundry supply the statistics that real pipelines omit. [Ticket 218](../../.wayfinder/218-pa-sa-check-step.md) (issue #83) **deferred** an analysis as a check step, and names one detector class, broken references, as the starting point if it is taken up. Recorded events that show thin statistics (S4.1) would be the reason to reopen it. **16. Target design.** Below. **17. Milestones.** S0.9, S4.1 to S4.4. **18.** At the end.

### What it can and cannot diagnose

| Situation | Can it help? | Why |
|---|---|---|
| A job failed with an error | Yes | Named in the events |
| A step started late | Yes | Start offsets are always present |
| A column disappeared or changed type | Yes, if schema facets are sent | Set difference |
| Fewer rows, more nulls, broken references | Only with statistics facets | Most producers send none (ticket 212) |
| Wrong values with normal counts and null rates | No | Nothing measures it |
| A cause outside the lineage, such as credentials or a full disk | Only the job that failed | No node represents it |
| Two unrelated failures in one run | Partly | Ranked list, no separation |
| A failure in the first few runs | No | Needs at least five healthy runs |

### Correlation and cause

The ranker says which node deviated first and strongest, upstream of the symptom. That is a time-ordered correlation along known dependencies. It is good grounds for where to look first, and it is not proof of cause. The page and the report should say "look here first" and avoid "root cause" for a single Suspect. A causal claim would need an intervention, such as a rerun with corrected input, which the module rightly does not perform.

### Target design

- **Baseline policy, recorded on every Investigation:** the last N completed runs (provisionally 30), at least five, without runs whose own Investigation was accepted as a failure, and with the reason for each exclusion.
- **Coverage first.** `blind_detectors` already lists what could not be judged. Show it above the ranking.
- **Real evidence.** Record events from a local Airflow with faults injected by hand, and use the recordings as a labelled test set. Installing Airflow needs permission (MD-07).
- **A second workflow** with a different shape: a fan-out, a retry and a shared dimension.

**Definition of done.** A published result on recorded runs, separate from the simulated one. Every page states which kind it shows. Baseline selection is recorded and tested.

**Risks.** Real events may show that only two or three classes are practical; publish that. **Dependencies.** MD-03, MD-07.

---

## 4. ContractBreaker

**1. Original purpose.** Contract testing built on Hypothesis and Schemathesis, with deterministic pass or fail ([ticket 303](../../.wayfinder/303-cb-mvp-scope.md)). **2. Actual purpose.** An evidence layer around Schemathesis: it runs the tool, keeps what failed, replays it, and records a Verdict.

**3. Users.** A developer with an OpenAPI service on their own machine. **4. Workflows.** `contract run`, `replay`, `report`, `verdict`, `eval`.

**5. Architecture.** An adapter runs the pinned Schemathesis CLI in a subprocess and parses its report files ([ADR 0017](../adr/0017-contractbreaker-runs-the-schemathesis-cli.md)). The module depends on no other module. **6. Algorithms.** Schemathesis generates; three own checks add side-effect and repetition rules; each failure is grouped by check and operation and replayed three times.

**7. Data structures.** Contract, ContractRun, Violation, replay results; credentials and response bodies removed.

**8. Evaluation evidence.**

| Set | Credited | Detected before replay | Plain Schemathesis, credited | Bar |
|---|---|---|---|---|
| Development, 54 cases | 35 (0.65) | 53 (0.98) | 32 (0.59) | 0.90 |
| Holdout | 0.61 | Not recomputed | 0.61 | 0.80 |

No false positives on the clean service. Own checks: 3 of 9 on development, 0 of 3 on the holdout.

**9. Weaknesses.** F-01, F-15, F-27, F-30. Contracts split over several files are refused. **10. Performance.** 500 s for the development set, bar 120 s. **11. Security.** Loopback only, safe methods only on a person's own service, request budgets; F-16.

**12. UX problems.** No page. The terms "not reproducible" and "0 of 3" do not tell a person what to do. **13. Redundant features.** None. The baseline comparison should stay.

**14. Missing features.** Recording and replay of history; a shortest history; a clear outcome class; read endpoints. **15. Radical opportunities.** The journal below could later replay any recorded traffic against a new build of a service. **16. Target design.** Below. **17. Milestones.** S2.1 to S2.5, S1.5. **18.** At the end.

### Replay from an ordered journal

```mermaid
sequenceDiagram
  participant S as Schemathesis run
  participant J as Journal
  participant F as Fresh service
  participant R as Result
  S->>J: every request in order, credentials removed
  S->>J: failure at request k
  J->>F: failing chain alone
  alt fails again 3 of 3
    F->>R: reproduced alone
  else
    J->>F: requests 1 to k from a clean start
    F->>R: reproduced with history, or not
    J->>F: smaller and smaller histories
    F->>R: shortest history that still fails
  end
```

**Journal.** The ndjson report carries the engine's own requests and responses in order, but not the ones ContractBreaker's own checks send, about 2,000 of 3,000 in a sample run (corrected on 2026-12-24; ticket 309). Store the ordered requests as append-only events of the ContractRun: position, method, path, headers without credentials, body, response status and a hash of the response body. Response bodies stay out, as today.

**Clean start.** For the sample service, start a new process. For a person's service, only they can reset it, so prefix replay is offered only when they give a reset command, and never assumed. Without one, the result is "state-dependent, not confirmed".

**Identifiers.** A replayed history creates records whose identifiers may differ. Values that came from an earlier response must be bound again. Schemathesis links stateful steps by `parent_id`; history outside those links relies on the sample's predictable identifiers. This limit must be measured, not assumed.

**Outcome classes.** `reproduced_alone`, `reproduced_with_history`, `intermittent` (1 or 2 of 3), `not_reproduced`, `not_attempted` with a reason. Only the first two count as detections. The pass bar's definition, "reproduces on replay", is met by both, but whether the benchmark may count the second is the maintainer's to confirm (MD-05).

**Upper bound.** If every history replays, development detection would be 53 of 54. Expect less.

| Alternative | Why not first |
|---|---|
| Reset the service before each generated request | Hides the state bugs the tool should find; slow |
| Raise the number of replays | Results are 0 of 3 or 3 of 3; repetition adds nothing |
| Drop the replay requirement | Removes the module's promise |
| Use Schemathesis as a library | ADR 0017 chose the CLI for good reasons; the journal needs nothing more |

**Definition of done.** The existing bar version 1 is met or missed with every case in one outcome class. No dropped result without a count. Every Violation page shows the shortest steps to see it.

**Risks.** Histories of a thousand requests make replay slow; bisect and cap the time per Violation. **Dependencies.** A migration for the journal (MD-08); a new sealed defect set for the next release (MD-06).

---

## 5. Intent Compiler

**1. Original purpose.** Natural language to typed IR to deterministic execution (Documented). **2. Actual purpose.** Exactly that, with the compiler more mature than the language front end.

**3. Users.** Someone who wants a repeatable, reviewed extraction from a database; a reader interested in safe use of models. **4. Workflows.** `intent compile` (file or request), `plan`, `approve`, `run`, `report`, `eval`.

**5. Architecture.** Parser, IR, validation, compiler, runtime. A model produces only the written form; it never produces SQL that runs ([ADR 0018](../adr/0018-intent-compiler-compiles-a-typed-ir.md)). **6. Algorithms.** Five validation passes with stable rule codes; three drop rules and a filter pushdown; sqlglot to DuckDB SQL; execution on one thread with memory, time and row limits.

**7. Data structures.** Thirteen typed operations, a canonical JSON form and its hash, Plan, Approval bound to the hash, PlanRun and Steps.

**8. Evaluation evidence.** Release 0.2.0, `qwen3:8b`, prompt version 2:

| Set | Outcome right | Execution match | Bars |
|---|---|---|---|
| Development | 36/40 = 0.90 (0.77 to 0.96) | 24/28 = 0.86 (0.69 to 0.94) | Met |
| Holdout | 10/15 = 0.67 (0.42 to 0.85) | 5/11 = 0.45 (0.21 to 0.72) | 0.70 and 0.60: not met, not decidable |
| Text-to-SQL baseline, same model, own prompt | It wrote SQL for 2 of 4 holdout and 3 of 12 development requests that should be refused | 10/11 holdout, 23/28 development | A comparison only; it has no Approval |

No unauthorized run or write occurred. All references compile and repeat.

**9. Weaknesses.** F-04, F-05, F-22. Prompt version 2 fits the development cases and does not carry over, as `docs/AI_ENGINEERING.md` on `main` says (Documented). **10. Performance.** One model call of about 2,100 prompt tokens; runs are fast on demo data. **11. Security.** The strongest of the five modules. DuckDB's messages are shown and never stored, since they can quote a value (Verified).

**12. UX problems.** The written form is YAML on the command line. A non-author cannot tell whether a Plan answers the request. **13. Redundant features.** None. **14. Missing features.** Relationships in the catalog; a builder; a plain-language reading of a Plan; a preview.

**15. Radical opportunities.** Lifting SQL into the IR, below. **16. Target design.** Below. **17. Milestones.** S1.3, S3.1 to S3.3, S5.4. **18.** At the end.

### Layers

| Layer | Job | Trusts a model? |
|---|---|---|
| Input | Form, YAML, or request text | Only as a drafting aid |
| Catalog | Tables, columns, Keys and, new, reviewed Relationships | No |
| IR | 13 typed operations, canonical form, hash | No |
| Validation | Rule codes; new warning `join_not_in_graph` | No |
| Plan and Approval | SQL generated by the compiler, bound to a hash | No |
| Runtime | DuckDB, read-only, limited | No |

### Known joins first

Give the Catalog port the reviewed Relationships and, marked as unreviewed, the selected ones. Use them in three places: list them in the prompt; warn when a join matches none; offer them as the join choices in the builder. This is the cheapest improvement available, and it proves the claim that the modules belong together. Its effect on accuracy is unknown; measure it on the development cases before changing anything else.

### Lifting SQL into the IR (experiment, MD-04)

The same model writes correct SQL for 10 of 11 holdout cases and a correct Intent for 5 of 11. The recorded misses are mostly errors of notation: a column derived onto itself, a Step that does not exist, an unsupported expression (Documented). A likely reason is that the model has seen a great deal of SQL and none of this project's notation (Inferred). One sign against: in SQL it also attempts more requests that it should refuse, 3 of 12 against 1 of 12 on development.

**Proposal.** Let the model answer in SQL. Parse the text with sqlglot, translate the tree into the 13 operations, and refuse anything that does not fit. Then validate, plan, approve and compile as today. The SQL that runs is still written by the compiler from the typed IR. The model's text is never executed.

This contradicts the wording of ADR 0018 and ticket 405, which allow only the written form. It keeps their purpose. It needs an amendment, so the experiment comes first and stays in the evaluation.

| Compare on development cases | Decide |
|---|---|
| Outcome and execution match, both forms, three runs | Adopt only if better by more than the run-to-run spread |
| Refusals: does SQL make the model attempt requests it should refuse? | Reject if false compiles rise |
| Share of SQL that lifts | Reject if under a stated share, provisionally 0.8 |

### Hybrid interaction

Language should start an Intent, not be the only way to finish one. The builder shows tables, offers joins from the graph, lets the person add filters and measures, and shows the Intent, the Plan and a plain reading of it side by side. A request typed in words fills the same form. Every edit goes through the same validator. [06](06_UX_AND_DESIGN_SYSTEM.md) has the screen.

**Definition of done.** Known joins are used and unknown ones flagged. The next holdout is large enough for intervals no wider than ±0.10 ([08](08_EVALUATION_TESTING_AND_QUALITY.md)). Every Plan has a plain reading made by code, not by the model.

**Risks.** A small local model may stay below the bar; the builder makes the module useful anyway. **Dependencies.** MD-04, MD-06, and the `SchemaGraph` contract in [05](05_TARGET_ARCHITECTURE_AND_INTEGRATION_CONTRACTS.md).

---

## Rejected approaches, reviewed again

| Approach | Evidence against it | Still rejected? | What would reopen it |
|---|---|---|---|
| Name embeddings (#48) | Measured and dropped | Yes | A new benchmark of non-English or abbreviated names |
| Leading-key columns as targets (#40) | Measured and dropped | Yes | Nothing foreseen |
| Recalibrating scores from Verdicts (#47) | Measured, no gain; few Verdicts exist | Yes | Hundreds of Verdicts from real sources |
| Model re-ranking of Suspects (#85) | The ranker is at its ceiling on these cases | Yes | Recorded real incidents with errors to fix |
| Dates as a gap from the parent (#153) | Missed more bars than conditioning | Yes | Nothing foreseen |
| SDV as the default generator | Fewer databases passed; licence | Yes | A licence change and better results |

Reviewing them did not produce a reason to reverse any. The proposals above differ from each: the undecided tier changes no score, and order-aware links change no value.
