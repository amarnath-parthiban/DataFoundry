# 03. Product strategy and specification

Everything in this document is **Recommended** unless labelled otherwise. Findings (`F-xx`) are in [02](02_CURRENT_STATE_AUDIT.md), roadmap items (`S#.#`) and decisions (`MD-xx`) in [12](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md).

## Identity

**DataFoundry is a local workbench that works out what a database means, shows its evidence, and lets a person's review feed everything built on top.**

Today it is described as five independent modules (Documented, `CLAUDE.md` and `PRODUCT.md`). That is accurate and hard to remember. The common thread already exists in the code: Schema Archaeologist owns the catalog, Data Mirage generates from its AnalysisRun, Intent Compiler reads its Snapshot. The recommended identity names that thread, the **reviewed schema graph**, and makes it visible.

ContractBreaker does not use the schema graph. It should not be forced to. It shares the project's method (evidence, replay, Verdicts, a published bar) and its record of executions, and is presented as the second door into the same workbench.

## Audience

| Audience | Need | Priority | Evidence |
|---|---|---|---|
| A reviewer of the portfolio: hiring manager, senior data or platform engineer | Decide in minutes whether the work is real and well judged | First | Documented: `CLAUDE.md` calls the project "a portfolio piece first" |
| A data engineer who has inherited an undocumented database | Understand the tables and joins, get a safe copy to work with | First real user | Inferred; no user has been interviewed |
| The maintainer | A demanding place to practise evaluation, AI boundaries and data engineering | Always | Documented |
| A team wanting a shared catalog, scheduler or test platform | A server product | Not served | Non-goal |

**Uncertain:** no evidence of outside use exists. The first-user claim is a hypothesis; the cheapest test is to watch two or three data engineers run the ten-minute journey below.

## Core problem and value

A person who inherits a database with no declared keys must guess how tables join. Catalog tools record what somebody writes down. Language models offer fluent guesses with no measure of doubt. Profilers describe columns and stop there.

DataFoundry proposes Keys and Relationships from the data itself, says how sure it is and why, says what it could not decide, and remembers what the person confirmed. The confirmed graph then does work: it generates a realistic copy, plans joins, and marks where a pipeline failure can spread.

## Product principles

1. **Evidence beside every claim.** No action on a claim is offered where its Evidence cannot be opened. F-02 breaks this today.
2. **Say "undecided".** A result between yes and no is shown as such (F-03).
3. **A person's decision is an input.** Verdicts and Approvals change what later steps do, and the change is visible.
4. **Useful without a model.** Every capability works with Ollama stopped. This is the existing rule 11.
5. **Read, never write.** Sources are read-only. New files go where the user says and never over an existing one.
6. **Misses are published next to results.** This is existing practice and a differentiator.
7. **One vocabulary.** Terms come from `GLOSSARY.md` in the CLI, the page, the reports and the code.

## Journeys

### One minute: "Is this real?"

A visitor opens the published site. They see one sentence of purpose, one real result with its Evidence, and the scorecard of all five modules with misses stated.

- **Today:** a landing page and per-module reports exist (Documented; the site was redesigned in #227). No single page shows a claim with its Evidence next to the scorecard.
- **Done when:** a first-time reader can say what the tool does and name one thing it does not do well, without scrolling through more than one page.

### Ten minutes: "Show me on something I know"

The visitor clones the repository and runs one command. It needs no database server, no model and no download beyond the package install. It analyzes a small bundled source, opens the page on the review queue, and lets them accept a Relationship with its Evidence in view, then see it in the exported diagram.

- **Today:** each module has a demo script. The in-memory stores make a no-database demo possible, which this audit used to run the page (Verified). There is no single command, and the page starts empty with CLI hints.
- **Done when:** the path from clone to first accepted Relationship takes under ten minutes on a clean machine, timed.

### One hour: "Use it on mine"

The person registers their own copy of a database, takes a Snapshot, analyzes it, reviews the undecided claims, exports DDL or a diagram, generates a synthetic copy, and runs one approved Intent against it.

- **Today:** possible through about eight CLI commands and three identifiers copied by hand (Verified from the command list).
- **Done when:** every step after registration can be started or found from the workspace overview, and each step's result links to the next.

## Lifecycle

```mermaid
flowchart LR
  A["Register a source"] --> B["Snapshot"]
  B --> C["Analyze"]
  C --> D["Review claims with Evidence"]
  D --> E["Reviewed schema graph"]
  E --> F["Export DDL, DBML, Mermaid"]
  E --> G["Generate a synthetic copy"]
  E --> H["Compile and approve an Intent"]
  H --> I["Investigate a failed run"]
  G --> H
  D -.->|"next run remembers Verdicts"| C
```

Every arrow exists in some form today except two: the reviewed Relationships do not reach the Intent step (F-04), and nothing in the product shows a person the whole path (F-19). An Intent's run already emits OpenLineage events that `autopsy ingest` accepts (Documented, issue #187).

## Core capabilities

| Capability | Module | Now | Target |
|---|---|---|---|
| Know the structure | Schema Archaeologist | Snapshots of PostgreSQL, SQLite, MySQL and MariaDB, DuckDB files, and Parquet or CSV folders | The same, with coverage stated: what was checked, capped or failed |
| Infer Keys and Relationships | Schema Archaeologist | Selected claims with scores | Selected, undecided and declared claims |
| Review | Page and CLI | Accept or reject | The same with Evidence, order by doubt, and a note |
| Generate a copy | Data Mirage | Per-table copula, valid links | Links that follow order and parent values where the source does |
| Judge a copy | Data Mirage | Fidelity and privacy audit | The same, with effect sizes and cross-table fidelity in the bar |
| Explain a failure | Pipeline Autopsy | Ranked Suspects on simulated runs | Measured on recorded runs; says what it cannot diagnose |
| Test a service | ContractBreaker | Violations that reproduce in isolation | Violations with the shortest history that reproduces them |
| Ask for data | Intent Compiler | Written Intent or model front end, approved Plan | The same, with known joins offered and unknown joins flagged |
| Trust the tool | All | Reports per release | One scorecard with intervals and simulated or real labelled |

## Non-goals

- No hosted, multi-user or network-exposed service.
- No writes to a source, and no execution of SQL written by a model.
- No general data catalog and no fuzzing engine. This is existing rule 12.
- No claim of privacy. The audit measures risk; the experimental `dp` generator covers part of each table only.
- No autonomous repair. Recovery stays a recommendation at most ([ticket 214](../../.wayfinder/214-pa-recovery-planning.md)).
- No chat interface as the main way in. Language is one input to a typed form.

## Success metrics

Current values are from published reports. **Targets are provisional** and become pass bars only through the maintainer.

| Metric | Now | Provisional target | Why |
|---|---|---|---|
| Relationship recall among selected claims | 0.80 | Keep, report the interval | The hard misses lack information in the data |
| Relationship recall among claims shown for review | 0.80 (nothing else is shown) | 0.85 or more, with at most 10 extra rows per database on average | F-03; the ceiling is 0.88 |
| Verdicts recorded with Evidence opened | Not possible on the page | All | F-02 |
| ContractBreaker detection after replay | 0.65 | 0.90, the existing bar | F-01 |
| Intent Compiler execution match on unseen requests | 0.45 of 11 | An interval no wider than ±0.10, then a bar | F-05 |
| Time from clone to first Verdict | Not measured | Under 10 minutes | Journey two |
| Pages where a result shows its uncertainty | Some | All | Principle 6 |

## Differentiators

1. **It says how it could be wrong.** Confidence, rivals, undecided claims and published misses. Few tools in this space do this.
2. **A model that cannot act.** Typed Intent, validation, a hash-bound Approval and a separate compiler.
3. **Local and free.** No account, no upload.
4. **One reviewed graph, several uses.** This is the claim the product must still earn (F-04, F-19).

## Strategic alternatives

| Direction | For | Against | Judgement |
|---|---|---|---|
| **A. Keep five equal modules** | No change of plan. Each demo stands alone | Hard to explain in a sentence. The best work stays hidden. Effort spreads over five fronts | Rejected as the identity, kept as an architecture |
| **B. One workbench around the reviewed schema graph** | Clear story. Uses what exists. Directs effort to the gaps users meet | ContractBreaker fits only by method. Needs interface work | **Recommended** |
| **C. Cut to Schema Archaeologist and Data Mirage** | Sharp focus, least upkeep | Discards the strongest AI-safety example (Intent Compiler) and tested code | Rejected, but it is the fallback if time halves |
| **D. An AI data agent** | Fashionable, easy to demo | Contradicts rules 4, 9 and 11. A crowded field. Gives up what makes this project credible | Rejected |
| **E. A hosted team product** | Larger audience | Needs authentication, tenancy and operations. No evidence of demand | Rejected |

**Evidence for B:** Data Mirage and Intent Compiler already depend on Schema Archaeologist's `api`. The findings with the most user impact (F-02, F-03, F-04) all sit on the path from inference to use. **Costs:** roughly 36 to 54 hours for the first visible version (Stage 1). **Main risk:** interface work can absorb time without improving a measured result; each Stage 1 item therefore has a check that is not a matter of taste.

## Portfolio direction

The project's best argument to a senior reader is not breadth. It is the record of ideas that were measured and dropped: name embeddings, score recalibration, model re-ranking, SDV as the default. Publish that as a short "what did not work" page beside the scorecard. It costs little and few portfolios can show it.
