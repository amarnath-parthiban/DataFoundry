# 00. Executive brief

Audit date: 2026-12-23. **Audited commit: `d61906737fdce3b2ec8bde561fec22a0c39fb946`** (`origin/main`). Status: planning only. Nothing here is implemented or approved.

## Verdict

**DataFoundry is a well-built set of engines that has not yet become a product.** Its foundations are worth keeping: strict module boundaries, deterministic cores, sealed holdouts, append-only records and published misses. What needs to change is what happens after an engine produces a result, and how some results are measured.

**Recommended:** a **substantial reinvention of the product and its evidence flow on the existing engines**, not a rewrite and not more modules.

## Condition

| Area | Condition |
|---|---|
| Architecture and code quality | Strong. 20 of 20 boundary contracts hold, strict types pass, 922 tests pass |
| Evaluation culture | Exceptional for a personal project; the statistics need work |
| Security | Careful. No critical finding |
| Product and interface | Thin. Five tools side by side, and Evidence that never reaches the reviewer |
| Real-world evidence | Absent for Pipeline Autopsy and ContractBreaker, whose benchmarks the project simulates |
| Releases | Four modules released; Pipeline Autopsy is not |

## Key discoveries

New in this audit. Each is **Verified**: checked in code or recomputed from published reports. The cause given for the first is **Inferred**. Full list in [02](02_CURRENT_STATE_AUDIT.md).

1. **ContractBreaker detects 53 of 54 defects and is credited with 35.** The rest are lost on replay, because the replay omits the requests that created the state (F-01).
2. **The Review page asks for a decision without its Evidence.** The API already sends it (F-02).
3. **Twelve of the 29 missed Relationships scored between 0.2 and 0.5 and were silently dropped.** Showing them for review would add at most 45 rows over five databases (F-03).
4. **Intent Compiler never sees the Relationships** that Schema Archaeologist infers (F-04).
5. **Several published "misses" are undecidable.** Intent Compiler's holdout result of 0.67 has an interval of 0.42 to 0.85 around a bar of 0.70 (F-05).
6. **One calibration bar passes with a scorer that always answers zero** (F-08).

Already documented by the project, and confirmed: the broken weekly mutation gate (F-09), version numbers that do not identify the code (F-10), Pipeline Autopsy's simulated evidence (F-07), and Data Mirage's date order (F-06).

## Strategic recommendation

Build around one idea: **a reviewed schema graph that the rest of the workbench uses.** Schema Archaeologist proposes it, a person reviews it with Evidence, Data Mirage and Intent Compiler consume it. ContractBreaker shares the method and the record of executions, not the graph. [03](03_PRODUCT_STRATEGY_AND_SPECIFICATION.md) gives the alternatives and why they lose.

## Preserve, change, remove

| Preserve | Change | Remove or stop |
|---|---|---|
| Module boundaries and the modular monolith | Claims gain an "undecided" tier | Further feature tuning against the same five databases |
| Scoring models and thresholds | The Review page shows Evidence and orders by doubt | Work on the `dp` generator beyond its published experiment |
| Approval bound to a Plan's hash; no model-written SQL runs | Replay uses an ordered journal from a clean start | The calibration bar in its present form (needs approval) |
| Sealed holdouts and published misses | Every bar is reported with an interval and a decision rule | Reading simulated accuracy as diagnostic accuracy |
| Offline reports, local only, no account | Modules exchange versioned contracts | Merged branches and worktrees, by the maintainer |
| Rejected ideas stay rejected, with reasons | Links in synthetic data follow order and parent values | |

## Key risks

| Risk | Response |
|---|---|
| Interface work absorbs time without improving a result | Each item has a check that is not taste |
| Order-aware links do not fix date order without a privacy cost | Prototype first; pull request #224 stays in reserve |
| Longer replays make ContractBreaker slower, when it is already four times over its time bar | Time cap for each Violation; bisection |
| A small local model stays below the bar | The builder makes Intent Compiler useful without it |
| One developer, 10 to 15 hours a week | Stages end in something shippable; the plan can stop after any of them |

The full register is in [12](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md).

## Roadmap overview

| Stage | Outcome | Hours, provisional |
|---|---|---|
| 0. Truth and stabilization | Gates measure something, versions identify code, documents match | 27 to 44 |
| 1. Evidence surface | A person can review with Evidence, see undecided claims, and follow links | 36 to 54 |
| 2. ContractBreaker replay | Detected defects are proved, with the shortest history | 28 to 45 |
| 3. Using the graph | Known joins in Intent Compiler; ordered links in Data Mirage | 58 to 88 |
| 4. Real evidence for Pipeline Autopsy | A result on recorded runs | 30 to 52 |
| 5. One product | Guided first run, scorecard, storage care, Intent builder, release | 48 to 73 |

About 227 to 356 hours, or 15 to 36 weeks at 10 to 15 hours a week. A shorter path of 103 to 161 hours still changes the product; [12](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md) lists it. These are estimates by judgement.

## Decisions only the maintainer can make

**Maintainer decision required** for each of these: pull request #224 (MD-01), the version rule (MD-02), releasing Pipeline Autopsy on simulated evidence (MD-03), an amendment to ADR 0018 (MD-04), pass-bar changes (MD-05), new holdouts (MD-06), downloads (MD-07), migrations (MD-08), and four more. All are set out with options in [12](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md).

## Scope and limits of the evidence

- Read-only audit of an export of the audited commit. The user's checked-out branch, `feat/mirage-cross-table-date-order`, is eight commits behind it.
- Run here: lint, format, boundaries, types, the default test suite, the page build, and the page on demo data.
- Not run: PostgreSQL and MySQL tests, benchmarks, any model, any holdout, `scripts/verify.py`. Their published or CI results were used.
- No external user, real pipeline or production service was observed, by this audit or by the project.

## The documents

| # | Document | Canonical for |
|---|---|---|
| 00 | This brief | Verdict |
| 01 | [Repository reconnaissance](01_REPOSITORY_RECONNAISSANCE.md) | Evidence labels, what was run |
| 02 | [Current state audit](02_CURRENT_STATE_AUDIT.md) | Findings `F-01` to `F-30` |
| 03 | [Product strategy and specification](03_PRODUCT_STRATEGY_AND_SPECIFICATION.md) | Identity, journeys, non-goals |
| 04 | [Module capability review](04_MODULE_CAPABILITY_REVIEW.md) | Each module's design direction |
| 05 | [Target architecture and integration contracts](05_TARGET_ARCHITECTURE_AND_INTEGRATION_CONTRACTS.md) | Contracts `C1` to `C8` |
| 06 | [UX and design system](06_UX_AND_DESIGN_SYSTEM.md) | Screens and components |
| 07 | [AI engineering standards](07_AI_ENGINEERING_STANDARDS.md) | Use of models, coding agents |
| 08 | [Evaluation, testing and quality](08_EVALUATION_TESTING_AND_QUALITY.md) | Statistics policy, quality gates |
| 09 | [Security, privacy and governance](09_SECURITY_PRIVACY_AND_GOVERNANCE.md) | Threats `T-01` to `T-16` |
| 10 | [Performance, reliability and operations](10_PERFORMANCE_RELIABILITY_AND_OPERATIONS.md) | Workload classes, limits |
| 11 | [Engineering workflow and definition of done](11_ENGINEERING_WORKFLOW_AND_DEFINITION_OF_DONE.md) | How work is done |
| 12 | [Roadmap, decisions and risk register](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md) | Items `S#.#`, decisions `MD-xx`, risks `RK-xx` |
