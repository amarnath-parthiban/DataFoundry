# 12. Roadmap, decisions and risk register

Canonical for roadmap items `S#.#`, decisions `MD-01` to `MD-12` and risks `RK-01` to `RK-12`. Findings `F-xx` are in [02](02_CURRENT_STATE_AUDIT.md).

**Nothing here is approved.** Statements about today are Verified or Documented as [02](02_CURRENT_STATE_AUDIT.md) marks them; everything planned is a proposal. Commitment words: **Required** (needed for the project's own rules to hold), **Recommended**, **Deferred**, **Speculative**, **Maintainer decision required**. Effort is a judgement for one developer who knows the code, at 10 to 15 hours a week.

## Three ways forward

Scores from 1 (poor) to 5 (good) are judgements.

| Criterion | A. Incremental | **B. Substantial reinvention** | C. Rebuild |
|---|---|---|---|
| Engineering quality | 4 | 5 | 3 at first |
| Delivery risk (5 is low) | 5 | 4 | 1 |
| Development time | 5 (60 to 90 h) | 3 (227 to 356 h) | 1 (600 h or more) |
| Complexity of the work | 5 | 3 | 1 |
| Technical debt removed | 2 | 4 | 3, with new debt |
| Reuse of tested code | 5 | 5 | 1 |
| Migration risk (5 is low) | 5 | 4 | 1 |
| Coherence of the product | 2 | 5 | 4 |
| Portfolio value | 3 | 5 | 2 |
| Maintainability | 3 | 4 | 3 |
| Extensibility | 3 | 4 | 4 |

- **A** repairs gates and documents and continues issue by issue. It leaves the product as five tools.
- **B** keeps engines, boundaries, stores and controls. It redesigns what a person sees, what modules exchange, how replay works and how results are judged.
- **C** starts again on the same ideas.

**Recommendation: B.** Reasons: the audit found no defect in the foundations (20 of 20 boundaries hold, 922 tests pass, no critical finding); the serious findings sit at the edges between modules and people; and every one can be fixed by adding to the present structure. A is contained in B as Stages 0 and part of 1, so choosing B risks little: stopping early gives A.

**What would justify a rewrite.** Any one of these, and none holds today:

1. Two or more modules need a boundary that import contracts cannot express without copying most of a module.
2. App state cannot answer the needs of `SchemaGraph` or `ExecutionSummary` without changing stored records.
3. The product must serve several people over a network.
4. A core dependency (DuckDB, Schemathesis, sqlglot) is lost with no replacement behind its adapter.
5. A change of ordinary size regularly takes more than twice its estimate because of the structure, over a whole stage.

## Decisions already made, and new proposals

| Existing decision, kept | Where |
|---|---|
| Modular monolith; local; free | `CLAUDE.md`, tickets 001 and 012 |
| Deterministic cores; a model is optional | Rules 4 and 11, ADR 0009, 0014, 0018 |
| Append-only state in PostgreSQL | ADR 0003 |
| Schemathesis by CLI | ADR 0017 |
| Misses are published and do not block | `docs/EVALUATION_STRATEGY.md` |
| Rejected ideas in [04](04_MODULE_CAPABILITY_REVIEW.md) | Issues #40, #47, #48, #85 |
| Deferred: recovery planning (214), check step (218), production flag (413), database writes (414), ambiguous requests (412) | Tickets |

| New in this audit | Item |
|---|---|
| Undecided claims shown for review | S1.1 |
| Evidence on the Review page, ordered by doubt | S1.2 |
| `SchemaGraph` as a versioned contract | S1.3 |
| Replay from an ordered journal and a clean start | S2.1, S2.2 |
| Relationships given to Intent Compiler | S3.1 |
| SQL lifted into the IR, as an experiment | S3.2 |
| Order-aware links in Data Mirage | S3.4 |
| Intervals and an "undecided" result for bars | S0.8 |

Already known to the project and only scheduled here: S0.1, S0.2, S0.3, S0.4, S0.9, S4.1.

## Order of stages

The brief for this audit suggested six stages from stabilization to release. The order here differs in one respect: **ContractBreaker's replay comes before Data Mirage and Intent Compiler work.** It has the largest measured gap, a known cause, no dependency on other stages, and an existing bar that will show whether it worked.

```mermaid
flowchart TD
  S0["Stage 0: truth and stabilization"]
  S1["Stage 1: evidence surface"]
  S2["Stage 2: ContractBreaker replay"]
  S3["Stage 3: using the graph"]
  S4["Stage 4: real evidence for Autopsy"]
  S5["Stage 5: one product"]
  S0 --> S1
  S0 --> S2
  S0 --> S4
  S1 --> S3
  S1 --> S5
  S2 --> S5
  S3 --> S5
  S4 --> S5
```

Stages 1, 2 and 4 do not depend on each other. One developer should still do one at a time.

### Dependencies between items

```mermaid
flowchart LR
  S01["S0.1 mutation gate"]
  S02["S0.2 versions and commit"]
  S05["S0.5 coverage counts"]
  S08["S0.8 intervals"]
  S11["S1.1 undecided tier"]
  S12["S1.2 Evidence in Review"]
  S13["S1.3 SchemaGraph"]
  S14["S1.4 links and details"]
  S15["S1.5 Contracts tab"]
  S21["S2.1 journal"]
  S22["S2.2 clean-start replay"]
  S23["S2.3 shortest history"]
  S31["S3.1 known joins"]
  S32["S3.2 lifting experiment"]
  S33["S3.3 new holdout"]
  S34["S3.4 ordered links"]
  S35["S3.5 parent values"]
  S41["S4.1 recorded events"]
  S42["S4.2 baseline policy"]
  S51["S5.1 demo and overview"]
  S52["S5.2 scorecard"]
  S54["S5.4 Intent builder"]
  S55["S5.5 release"]
  S01 --> S11
  S02 --> S13
  S05 --> S11
  S11 --> S12
  S11 --> S13
  S12 --> S14
  S14 --> S51
  S13 --> S31
  S31 --> S32
  S32 --> S33
  S31 --> S54
  S21 --> S22
  S22 --> S23
  S23 --> S15
  S34 --> S35
  S41 --> S42
  S08 --> S52
  S08 --> S33
  S51 --> S55
  S52 --> S55
```

S1.5 can start with the present data; the arrow means that its shortest-history view waits for S2.3.

## Recommendation records

The ten recommendations that matter most, each with its alternatives. Acceptance criteria are in the stage tables below and priorities repeat them. Evidence is Verified unless marked.

| Item | Recommendation and reasoning | Alternatives not chosen | Benefit | Cost and risk | Depends on |
|---|---|---|---|---|---|
| **S2.1, S2.2** P1 | Replay from an ordered journal and a clean start. Results are 0 of 3 or 3 of 3, which points to state, not chance (cause Inferred) | More replays; reset before every request; drop the replay rule | Up to 18 more proved cases of 54 | 16 to 25 h; identifiers may differ (RK-01) | MD-08; MD-05 on what counts |
| **S1.2** P1 | Show Evidence beside the decision. The API sends it already | Link to the offline report; remove Verdicts from the page | Every Verdict has grounds | 10 to 14 h; scope (RK-05) | S1.1 for the full queue, MD-11 for tests |
| **S1.1** P1 | Keep candidates from 0.2 to 0.5 as undecided. Selection drops them today | Lower the threshold; retrain; leave as it is | Up to 12 more true Relationships seen, about 9 extra rows per database | 10 to 14 h; fatigue (RK-04) | S0.5, MD-08 |
| **S1.3, S3.1** P1 | Pass the reviewed graph to Intent Compiler under a versioned contract | A second lookup inside Intent Compiler; joins in the prompt only | Joins come from Evidence; unknown ones are flagged | 13 to 20 h; accuracy gain unknown (RK-07) | S0.2, S1.1 |
| **S3.4** P1 | Choose links that keep date order, change no value. The cause is blind linking (hypothesis unmeasured) | Merge #224; gap or repair variants, already measured and worse; leave it | Valid time order with the same column distributions | 12 to 18 h; may be infeasible (RK-02, RK-03) | MD-01 |
| **S0.8** P2 | Publish intervals, independent units and "undecided" | Keep point values; collect more cases first | Results say what they can support | 5 to 8 h; reads as an excuse (RK-06) | MD-05 before any bar moves |
| **S0.2** P1 | Development versions and commit on each run | Commit only; as now | Runs can be compared | 3 to 5 h | MD-02 |
| **S4.1** P2 | Record real events from a local Airflow | More simulation; wait for users | First evidence outside the simulator | 10 to 18 h; most detectors may be blind (RK-08) | MD-07 |
| **S3.2** P2 | Test SQL as an input form that is lifted into the IR | Larger local model; prompt version 3; few-shot examples | Possibly the largest gain in accuracy | 10 to 14 h; more wrong but valid Plans | S3.1, MD-04 |
| **S5.1** P1 | One command to a first Verdict, no server needed | A hosted demo; a video | A reviewer sees it work on their own machine | 10 to 15 h | S1.4 |

### Complexity, evidence and dependencies for every item

Complexity: **L** one place, known method; **M** several places or a stored format; **H** an open question.

| Item | Complexity | Depends on | Evidence required before it is called done |
|---|---|---|---|
| S0.1 | L | None | A weekly run with a score |
| S0.2 | L | MD-02 | Two stored runs from two commits; an old run loaded |
| S0.3 | L | None | Counts compared with the code |
| S0.4 | L | None | The written decision |
| S0.5 | M | None | Identical claims on two databases; two failure tests |
| S0.6 | L | None | Subprocess test on Windows and Linux |
| S0.7 | L | None | List of removed branches, each merged or confirmed |
| S0.8 | M | None | One evaluation file with intervals, checked by hand |
| S0.9 | L | MD-03 | Release report with label |
| S1.1 | M | S0.1, S0.5, MD-08 | Selected set compared on five databases |
| S1.2 | M | S1.1, MD-11 | Screens at four widths; browser tests |
| S1.3 | M | S0.2, S1.1 | Same synthetic output for a fixed seed |
| S1.4 | L | S1.2 | Address reload test |
| S1.5 | L | None; the history view waits for S2.3 | Refusal tests on new routes |
| S2.1 | H | MD-08 | One lost defect replayed by hand |
| S2.2 | H | S2.1, MD-05 | Development evaluation, three seeds |
| S2.3 | M | S2.2 | Median length and time |
| S2.4 | M | S2.2 | Cause of each missed own check |
| S2.5 | L | S2.2, MD-06 | One logged opening |
| S3.1 | M | S1.3 | Development results, three runs before and after |
| S3.2 | H | S3.1, MD-04 | Paired comparison on development cases |
| S3.3 | M | S0.8, S3.2, MD-06 | Hash of the sealed file |
| S3.4 | H | MD-01 | Five databases, three seeds, every bar |
| S3.5 | H | S3.4 | The same, with cross-table similarity |
| S3.6 | M | MD-05 for the margin | SF1 time before and after |
| S4.1 | H | S0.9, MD-07 | Recorded files with written ground truth |
| S4.2 | M | S4.1 | Unchanged simulated results |
| S4.3 | M | S4.1 | Results for each workflow |
| S4.4 | L | S4.2, S4.3 | Separate tables |
| S5.1 | M | S1.4 | A timed run on a clean machine |
| S5.2 | M | S0.8 | Page built from files only |
| S5.3 | M | MD-10 | A test for each part |
| S5.4 | H | S3.1 | A person without YAML knowledge completes one Intent |
| S5.5 | M | S5.1, S5.2 | Notes from three readers |

## Stage 0. Truth and stabilization (27 to 44 h)

*Outcome: gates measure something, versions identify code, and documents agree with it.*

| Item | Status, priority | Why and evidence | Acceptance | Risk | Hours |
|---|---|---|---|---|---|
| **S0.1** Repair Schema Archaeologist's mutation job | Required, P1 | F-09. Three weeks without a measurement | The weekly job scores mutants and compares with 0.73; zero mutants fails with a sentence | The score may now be under 0.73. Publish it, then add tests; do not lower the minimum | 2 to 4 |
| **S0.2** Development versions and commit on every run | Required, P1. MD-02 | F-10 | Two runs from different commits differ in what they store; old runs still load | None of note | 3 to 5 |
| **S0.3** Correct stale documents | Required, P1 | F-23, F-30 | `ARCHITECTURE.md` counts match; ADR 0018's state is decided by the maintainer; the seed statement has a dated correction; the threat model agrees with itself | None | 2 to 3 |
| **S0.4** Decide pull request #224 | **Maintainer decision required**, P1. MD-01 | F-06 | A written decision in the pull request and in ADR 0016 | Waiting makes the branch harder to use | 1 to 2 |
| **S0.5** Count caps and probe failures | Required, P1 | F-11 | A run with a lowered cap reports the count; each of the three silent handlers has a test | Small change to stored run data; optional field | 4 to 6 |
| **S0.6** Short environment for Schemathesis; explicit flag for remote MySQL | Required, P1 | F-16, F-18 | A marked variable is absent in the subprocess; a remote host without the flag is refused | A needed variable is missed on one system; test on Windows and Linux | 3 to 4 |
| **S0.7** Dependency updates #144 and #145; clear merged branches | Recommended, P2 | Open since 2026-12-06; F-29 | Both decided; the maintainer clears branches | Losing unmerged work; list first | 1 to 2 |
| **S0.8** Intervals and decisions beside every bar | Recommended, P2. MD-05 for any bar | F-05, F-08, F-14 | Next evaluation output holds intervals and decisions; no bar changed | Looks like softening. The rules in [08](08_EVALUATION_TESTING_AND_QUALITY.md) prevent it | 5 to 8 |
| **S0.9** Release Pipeline Autopsy 0.1.0, labelled simulated | **Maintainer decision required**, P2. MD-03 | F-07. The only module without a release | Report, page and README carry "simulated"; what cannot be diagnosed is listed first | Readers take 1.00 at face value | 6 to 10 |

## Stage 1. Evidence surface (36 to 54 h)

*Outcome: a person can review with grounds, see what was undecided, and follow a result to its source.*

| Item | Status, priority | Why and evidence | Acceptance | Risk | Hours |
|---|---|---|---|---|---|
| **S1.1** Undecided tier | Recommended, P1. MD-08 | F-03: 12 of 29 misses scored 0.2 to 0.5 | Selected set is identical on five databases; recall among shown claims is reported and at least 0.85; at most 10 extra rows per database on average | Review fatigue | 10 to 14 |
| **S1.2** Evidence in Review, ordered by doubt; first browser tests | Recommended, P1. MD-11 | F-02, F-21 | No decision control without Evidence on screen; all controls visible at four widths; five browser tests in CI | Taste takes over; the criteria decide | 10 to 14 |
| **S1.3** `SchemaGraph` version 1 | Recommended, P1 | F-04; contract `C1` | Data Mirage reads joins only through it, with identical output for a fixed seed | Too much in the first version; keep to the table in [05](05_TARGET_ARCHITECTURE_AND_INTEGRATION_CONTRACTS.md) | 5 to 8 |
| **S1.4** Detail addresses and links | Recommended, P2 | F-19, F-24 | Every row opens a detail; copying its address works; identifiers are short | None | 6 to 10 |
| **S1.5** ContractBreaker in the API and page | Recommended, P2 | F-19 | Runs and Violations are listed with their replay command; refusal tests cover the new routes | None | 5 to 8 |

## Stage 2. ContractBreaker replay (28 to 45 h)

*Outcome: what is detected is proved, with the fewest steps.*

| Item | Status, priority | Why and evidence | Acceptance | Risk | Hours |
|---|---|---|---|---|---|
| **S2.1** Ordered journal | Recommended, P1. MD-08 | F-01, F-27 | Requests are stored in order without credentials; dropped results are counted; the threat model covers it. **First step, 2 h: replay one lost defect by hand with its history** | If that step fails, stop and rethink the stage | 8 to 12 |
| **S2.2** Replay from a clean start; outcome classes | Recommended, P1. MD-05 on what counts | F-01: 53 detected, 35 credited | Every development case is in one class; the result is published against bar version 1, met or not | Identifiers that differ after a restart | 8 to 13 |
| **S2.3** Shortest history | Recommended, P2 | The bar allows one step more than the shortest | Median length is published; each Violation takes under a stated time | Slow bisection | 5 to 8 |
| **S2.4** Own checks and time | Recommended, P2 | F-15 | Each missed own-check case has a named cause; development time is published by phase | The 120 s bar may be wrong for longer replays (MD-05) | 4 to 7 |
| **S2.5** New sealed defects and release 0.2.0 | **Maintainer decision required**, P2. MD-06 | The first holdout shaped this work | Opened once and logged; misses first in the note | | 3 to 5 |

## Stage 3. Using the graph (58 to 88 h)

*Outcome: reviewed Relationships improve two other modules, measurably.*

| Item | Status, priority | Why and evidence | Acceptance | Risk | Hours |
|---|---|---|---|---|---|
| **S3.1** Known joins in Intent Compiler | Recommended, P1 | F-04 | A join outside the graph gives a warning with a code; development results before and after are published | No gain in accuracy; the warning is still useful | 8 to 12 |
| **S3.2** Lifting experiment | **Maintainer decision required**, P2. MD-04 | Same model: 10 of 11 right in SQL, 5 of 11 as Intent; but SQL for 2 of 4 requests to refuse, against 1 of 4 | Adopt only under the three tests in [04](04_MODULE_CAPABILITY_REVIEW.md); otherwise record as rejected | More wrong but valid Plans | 10 to 14 |
| **S3.3** New sealed Intent holdout, about 60 requests over two schemas | Recommended, P2. MD-06 | F-05 | Interval about ±0.12 on outcome; hash committed before the change it judges | Writing good cases is slow | 8 to 12 |
| **S3.4** Order-aware links, prototype then feature | Recommended, P1 | F-06, MD-01 | ADR 0016's own acceptance: order holds, and no bar is newly missed on five databases and three seeds. **First step, 3 h: one link on one table** | No feasible assignment with several parents | 12 to 18 |
| **S3.5** Links that follow parent values; cross-table bar | Speculative, P3 | Chinook line price: 0.50 now, 0.94 in a prototype that raised privacy misses | Cross-table similarity rises with no privacy measure worse | Repeats #224's trade | 14 to 22 |
| **S3.6** Optional baseline; margin for rare copies | Recommended, P2. MD-05 for the margin | F-14, F-20 | At least 30% less time at SF1 without the baseline, same rows; the margin is set from real against real | Moving a privacy bar | 6 to 10 |

## Stage 4. Real evidence for Pipeline Autopsy (30 to 52 h)

| Item | Status, priority | Why and evidence | Acceptance | Risk | Hours |
|---|---|---|---|---|---|
| **S4.1** Recorded events from a local Airflow with faults put in by hand | **Maintainer decision required**, P2. MD-07 | F-07; ticket 212 asks for it | At least 20 recorded runs with 6 faults; which classes could be judged is published | Airflow on Windows needs WSL2; thin events | 10 to 18 |
| **S4.2** Baseline policy | Recommended, P2 | F-13 | Window, minimum and exclusions are stored with each Investigation; simulated results unchanged | None | 6 to 10 |
| **S4.3** Second workflow; more cases with an early symptom | Recommended, P3 | F-07 | Results per workflow; at least one miss class is not empty | It stays at 1.00 and says little | 10 to 16 |
| **S4.4** Release 0.2.0 with separate results | Recommended, P2 | | Simulated and recorded are never pooled | | 4 to 8 |

## Stage 5. One product (48 to 73 h)

| Item | Status, priority | Why and evidence | Acceptance | Risk | Hours |
|---|---|---|---|---|---|
| **S5.1** `datafoundry demo` and Overview | Recommended, P1 | F-19; journey two in [03](03_PRODUCT_STRATEGY_AND_SPECIFICATION.md) | From clone to first Verdict in under 10 minutes, timed on a clean machine without PostgreSQL or Ollama | Bundled data needs a licence check | 10 to 15 |
| **S5.2** Scorecard | Recommended, P1 | Contract `C7` | All five modules on one page with intervals, decisions and labels; built from files, no typed numbers | None | 8 to 12 |
| **S5.3** Storage, status, a run without values, live reads | Recommended, P2. MD-10 | F-12, F-17, F-25 | Four commands or options, each with a test; the PostgreSQL snapshot question is answered | Scope; each part can stand alone | 10 to 15 |
| **S5.4** Intent builder, first form | Recommended, P3 | F-22 | One table, joins from the graph, filters and measures; works without Ollama; same validator | Grows without end; limit it to these | 14 to 20 |
| **S5.5** Portfolio release | Recommended, P1 | | Checklist in [11](11_ENGINEERING_WORKFLOW_AND_DEFINITION_OF_DONE.md); three outside readers complete journey one; "what did not work" page | Nobody available to test | 6 to 11 |

**Total: 227 to 356 h, or 15 to 36 weeks.** A shorter path that still changes the product is Stages 0 and 1, S2.1, S2.2, S5.1, S5.2 and S5.5: about 103 to 161 h.

## Release plan

| Release | After | Leads with |
|---|---|---|
| Pipeline Autopsy 0.1.0 | S0.9, if approved | What it cannot diagnose |
| Schema Archaeologist 0.3.0 | Stage 1 | Undecided claims; opens the MusicBrainz holdout only with MD-06 |
| ContractBreaker 0.2.0 | Stage 2 | Before and after replay |
| Intent Compiler 0.3.0 and Data Mirage 0.2.0 | Stage 3 | Known joins; date order, or why not |
| Pipeline Autopsy 0.2.0 | Stage 4 | Recorded runs |
| DataFoundry 1.0 | Stage 5 | One product and its scorecard |

## Decisions for the maintainer

A recommendation is not an approval.

**MD-01. Pull request #224 and ADR 0016.** Options: (a) merge and document the privacy miss; (b) hold, and prototype order-aware links first; (c) leave dates independent and document it; (d) merge behind an option, off by default. *Recommended: (b), then (a) or (d) with the prototype's numbers in hand.* Evidence: distance-to-closest-record share 0.603 and 0.721 against 0.6 on two seeds; order violations fall from up to 0.90 to near 0. Consequence of waiting: copies keep impossible dates for some weeks. Approval needed: accepting a known privacy regression. **Decided (maintainer):** (b), and on 2026-12-24, with the prototype's numbers, to build the order-aware links ([ADR 0022](../adr/0022-child-rows-are-dealt-to-parents-that-come-before-them.md)). What happens to #224 is open.

**MD-02. Versions between releases.** Options: (a) development versions plus commit; (b) commit only; (c) as now. *Recommended: (a).* Evidence: F-10. Consequence of (c): stored runs cannot be compared with confidence.

**MD-03. Release Pipeline Autopsy on simulated evidence.** Options: (a) release 0.1.0 with a clear label; (b) wait for recorded runs; (c) do not release. *Recommended: (a).* It is complete and tested, and the label keeps it honest. Consequence of (b): four of five modules released for months.

**MD-04. SQL as an input form.** Options: (a) allow the experiment inside the evaluation; amend ADR 0018 only if it wins; (b) keep the written form only. Also confirm ADR 0018 as accepted, since its condition is met. *Recommended: (a).* Consequence: model-written SQL is parsed and never run, as ADR 0019 already allows for the baseline. **Decided in part (maintainer, 2026-12-24):** (a), the experiment inside the evaluation, on development cases only. Adopting it is a separate decision, made with the numbers. Whether ADR 0018 is confirmed as accepted was not asked. Result: SQL passes all three tests once the answer can also name a file or page ([AI_ENGINEERING](../AI_ENGINEERING.md)). The amendment to ADR 0018 was accepted on 2026-12-24: the build may start, and a release waits for a new sealed set (S3.3).

**MD-05. Changes to bars.** Four separate questions: the calibration measure; a margin for rare copies; whether a Violation that needs its history counts as reproduced; the ContractBreaker time bar. *Recommended: decide each before looking at new results, raise the bar's version, and never re-judge a published release.* A second Key measure that counts a smaller correct Key can be reported without touching the bar. **Decided in part (maintainer, 2026-12-24):** a ContractBreaker Violation that reproduces every time with its history counts as reproduced, and the rate without such Violations is shown beside it. The bar's limits and its version 1 stay, and the 0.1.0 reports are not judged again. **Also decided (maintainer, 2026-12-24):** the rare-copy bar stays as it is, with no margin. S3.6 measured real against real: no split went over the bound, so chance gives no ground for a margin ([EVALUATION_STRATEGY](../EVALUATION_STRATEGY.md)). The other two questions are open.

**MD-06. Holdouts.** Opening MusicBrainz at the next Schema Archaeologist release; writing new sealed sets for Intent Compiler and ContractBreaker. *Recommended: yes to all three, each logged.* Consequence of not writing new ones: no claim about unseen cases. **Decided in part (maintainer, 2026-12-24):** yes to a new sealed set for ContractBreaker, which is written and not opened (ticket 308). Later the same day, yes to writing the new sealed set for Intent Compiler (S3.3): 60 cases over Northwind and Chinook (ticket 409). Opened once, the same day, on the maintainer's word: prompt version 3 misses both bars and is not released. MusicBrainz is still open.

**MD-07. Downloads.** The `employees` data (#214) and Airflow, for recording only and outside the project's dependencies. *Recommended: Airflow yes, in WSL2; `employees` when Schema Archaeologist work resumes after Stage 1.* Both are third-party software or data; check licences first. **Airflow decided (maintainer, 2026-12-24):** yes, from PyPI into its own WSL2 environment. S4.1 recorded 24 runs with it, and RK-08 came true: 8 of 12 faults were blind ([EVALUATION_STRATEGY](../EVALUATION_STRATEGY.md)).

**MD-08. Migrations.** Applying `0010` and `0011` to the working database; writing new ones for the tier and the journal. *Recommended: back up, apply `0010` and `0011` during Stage 0, then add one migration for each stage that needs it.* Consequence of waiting: two modules never store anything in practice (F-28).

**MD-09. Missed bars.** Pursue or accept Schema Archaeologist's recall of 0.80 and 0.82 against 0.85. *Recommended: accept for selected claims, and pursue recall among shown claims.* Evidence: 14 of 29 missed Relationships scored under 0.1 or had no data to score.

**MD-10. Real values and retention.** Options A to D in [09](09_SECURITY_PRIVACY_AND_GOVERNANCE.md). *Recommended: B, an option to store none.* Approval needed: any exception to immutability. **Decided (maintainer, 2026-12-25):** B, `analyze --no-values`. F-17's "up to ten sample values" was wrong: Findings hold counts, and the minimum and maximum were the only stored values.

**MD-11. A browser driver for tests.** *Recommended: yes, one development dependency, in CI and locally.* Without it the page stays untested. **Decided (maintainer, 2026-12-24):** yes, with the download of its browser. `axe-core`, for the accessibility scan, was approved the same day as a second development dependency.

**MD-12. Wider reach.** Unsafe methods against a person's service, access over a network, several users (#81), writes to a database (#184). *Recommended: no to all.* Each breaks an assumption that the security model rests on.

## Risk register

| ID | Risk | Likelihood | Impact | Early sign | Response |
|---|---|---|---|---|---|
| RK-01 | A replayed history does not reproduce because identifiers or time differ | Medium | High for Stage 2 | The two-hour check in S2.1 fails | Rebind identifiers from responses; otherwise publish "state-dependent" as its own class |
| RK-02 | Order-aware links fail with several parents | High | Medium | Prototype on AdventureWorks | Limit to one parent and report the rest; fall back to MD-01 (a) or (d) |
| RK-03 | Order-aware links also harm privacy | Medium | High | Closest-record share on three seeds | Stop; the cause is the small tables, not the method |
| RK-04 | Undecided claims annoy more than they help | Medium | Medium | More than 10 rows per database, or few accepts | Raise the lower limit; keep them in a separate list |
| RK-05 | Interface work expands | High | Medium | An item passes its upper estimate | Stop at the acceptance test |
| RK-06 | Intervals are read as excuses | Medium | High for trust | "Undecided" used in a headline | Rule in [08](08_EVALUATION_TESTING_AND_QUALITY.md); misses first |
| RK-07 | The local model does not improve | Medium | Low | S3.1 and S3.2 show no gain | The builder; the module stands without a model |
| RK-08 | Recorded pipelines show that most detectors are blind | High | Medium | First recording | Publish it; reopen ticket 218 |
| RK-09 | An upgrade breaks a pinned tool: Schemathesis, DuckDB, Ollama | Medium | Medium | Monthly updates fail | Adapters and recorded report tests |
| RK-10 | Plans and documents go stale again | High | Medium | A count is wrong | One source for each fact; retire this folder once decided |
| RK-11 | Time falls away, and work stops half way | Medium | Medium | No merge for two weeks | Stages end whole; use the shorter path |
| RK-12 | New shared contracts freeze too early | Medium | Medium | Version 2 within a stage | Move a type only when a second module needs it |

## Deferred, with what would reopen each

| Work | Reopen when |
|---|---|
| Recovery planning (#75; its unverified, rule-based plan was taken up on 2026-12-24, ticket 214), calibrated confidence (#78) | Recorded cases exist and accuracy is under 1.00 |
| Check step (#83, ticket 218) | S4.1 shows that statistics are missing |
| OpenTelemetry (#86, closed as not planned, ticket 022), worker, services | The conditions in [10](10_PERFORMANCE_RELIABILITY_AND_OPERATIONS.md) hold |
| Several users (#81, closed as not planned, ticket 021) | A real person needs it |
| Clarifying questions (#188, ticket 412) | The front end meets its bar on a new holdout |
| Columnar memory in Data Mirage | After S3.4 |

## Speculative ideas

Not planned, and not to be started without a ticket: reading joins from view definitions; choosing the next claim by how much it settles; using the journal to compare two builds of a service; SQLite as app state.

## First implementation cycle

About two weeks. It changes no result that a person sees, except that more is stated.

### Step 1. Make the mutation gate measure again (S0.1, 2 to 4 h)

- **Why.** The project claims a minimum that nothing has checked for three weeks.
- **Where.** `modules/schema_archaeologist/tests/test_run_diff.py:15`, `modules/schema_archaeologist/tests/test_holdout.py:63` and `:79`; the "Minimum score" step of `.github/workflows/mutation.yml`.
- **What.** Find the repository root by walking up to a marker such as `uv.lock`, from the real location of the package. Print a sentence when no mutant was scored.
- **Verify.** Run `mutmut` on one module in WSL2; then start the workflow by hand. The score is a number, compared with 0.73.
- **Must not change.** The minimum; the tests' assertions; any source file of the module.
- **Way back.** Revert one pull request.

### Step 2. Say which code produced a run (S0.2, 3 to 5 h, after MD-02)

- **Why.** Twenty-two commits report the same version.
- **Where.** `algorithm_version()` in Schema Archaeologist's application layer and its counterparts; the package versions; the run configuration that is stored as JSON.
- **What.** Development versions. An optional commit and "changed files" mark, read once when a command starts, absent when there is no Git.
- **Expected.** New runs show both. Old runs show "not recorded".
- **Verify.** A test loads a stored run from before. Two commits give two values.
- **Must not change.** Stored rows, published reports, tags, scores.
- **Way back.** Revert; the optional field is ignored.

### Step 3. Count what was not checked (S0.5, 4 to 6 h)

- **Why.** "Absent" and "not checked" look the same.
- **Where.** `infrastructure/probe.py:328`, `:356`, `:390`; the candidate caps used at `application/analysis.py:152` to `:155`, all in Schema Archaeologist.
- **What.** Count checked, capped and failed, with the error's class. Store the counts with the run; show one line in the CLI and report.
- **Verify.** A test with a cap of 1 and one with columns that cannot be compared. Selected claims on Chinook and TPC-H are identical before and after.
- **Must not change.** Any score, threshold, cap or selected claim. No value may be logged.
- **Way back.** Revert; the field is optional.

### Step 4. Give Schemathesis less (S0.6, 3 to 4 h)

- **Why.** It can read every secret in the shell.
- **Where.** `modules/contract_breaker/src/contract_breaker/infrastructure/schemathesis_cli.py:285`; the MySQL branch of source registration.
- **What.** A short list of variables plus the chosen credential. A flag for a remote MySQL host.
- **Verify.** A marked variable does not reach the subprocess. The recorded-report tests and one sample run pass on Windows and in CI.
- **Must not change.** Request budgets, checks, detection on the quick sample.
- **Way back.** Revert one pull request.

### Step 5. Make the documents true (S0.3, 2 to 3 h) and ask for the decisions (S0.4)

- **Where.** `docs/ARCHITECTURE.md`, `docs/THREAT_MODEL.md`, the seed statement in ADR 0017, `GLOSSARY.md`.
- **Must not change.** A decision in any ADR. Corrections of fact are dated; states are changed only on the maintainer's word.
- **Then** put MD-01, MD-02, MD-03 and MD-08 to the maintainer in one short message.

**The cycle is done when** the weekly mutation job shows a score, a new run names its commit and its gaps, the subprocess test passes, no document in `docs/` contradicts the code on the points in F-23 and F-30, and the four decisions are written down.
