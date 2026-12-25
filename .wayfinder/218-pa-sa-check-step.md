---
id: "218"
title: A Schema Archaeologist analysis as a pipeline check step (#83)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

Status: decided 2026-12-06 (see Resolution). Drafted 2026-12-06 from issue #83.

## Question

Should Schema Archaeologist's Findings (orphaned values, violated declared keys and relationships, snapshot diffs) become Evidence for an Investigation, and by what route?

## The problem

The simulated pipeline emits its own data-quality facets, so Schema Archaeologist's analysis is not used as Evidence. [Ticket 207](207-pa-reuse-modules.md) kept the two modules apart in the MVP so the ranker reads one format and runs without app state or a model.

## What exists now

- The simulator emits OpenLineage facets for row counts, null rates and distinct counts, a `schema` facet, and an orphan count in `dataQualityMetrics` (`evaluation/simulator.py`, `_column_metrics`, `_FACET_VERSIONS`). The detectors read those (`anomaly_detection/detectors.py`): row-count drop, null or distribution shift, schema change, broken references, late input, job error.
- Those six detector classes already cover what Schema Archaeologist's four Finding kinds say in this pipeline: `orphaned_values` is the orphan count, `declared_*_violated` is mostly the same check against a declared constraint (the pipeline's DuckDB warehouse tables are built by SQL, so few declarations would exist to violate), and a snapshot diff is the schema facet diff.
- Boundary: `pipeline_autopsy` may import `schema_archaeologist.api` only, and already does for `load_benchmark` and `prepare_benchmark`. `api` exports `analyze`, `Finding`, `RunDiff`, `connect` and `in_memory`. An analysis needs a DataSource, an adapter set (PostgreSQL app state, or the in-memory adapters) and a scoring model (`load_model`).
- Rule 10 applies to Schema Archaeologist's records, which the pipeline would write to per run. Schema Archaeologist's analysis time is seconds to minutes on a real schema; the pipeline's runs are a cheap simulation today.
- Ticket 209 limits what an Investigation may log (no row values). Findings carry observed values and examples, so they would need the same care.

## Options

### A. The check step emits Findings as a custom OpenLineage facet

The simulator (a stand-in for a real check step) runs `analyze` on the warehouse tables and writes the Findings into a custom facet on the Job's output dataset. The ranker gains a detector that reads the facet. The ranker still reads one format and Pipeline Autopsy imports only the `api`.
- Cost: about 15-20 hours: facet schema and version, simulator step, one detector, an in-memory adapter wired into every simulated run (slower tests and evaluation), evidence citations, and re-running the pass bar.
- Risk: medium. It adds duplicate evidence for classes already detected, so AC@k will not move, and it will slow the evaluation (126 cases x an analysis each). The only new capability is naming the Schema Archaeologist claim in Evidence.

### B. Investigation calls Schema Archaeologist directly

An Investigation runs `analyze` on the data source behind the failed run and merges its Findings as Evidence.
- Cost: 20+ hours. Risk: high. `investigate` would need app state and a model, breaking "works from stored events alone" (ADR 0009), and the Investigation would no longer be reproducible from its stored events and config (rule 10 spirit). Not recommended.

### C. Defer until an external pipeline needs it

When #77's external sources are real (Airflow-shaped files today), a real pipeline would not emit our facets, and then an SA check step is the way to get orphan and declaration evidence out of a pipeline that has none. Until then it duplicates the simulator.

## Recommendation

C. The benefit is real only for a pipeline that does not emit its own quality facets, and the only pipelines we have do. If the maintainer wants the cross-module story anyway, do A on one detector class (broken references) and report that AC@k is unchanged. Portfolio value is low: the module integration is already shown by the benchmark loading, and ADR 0009 argues for a single input format.

## Questions for the maintainer

1. Is a second source of Evidence worth slower evaluation when it cannot move AC@k on the simulator?
2. If A, is one detector class (broken references) enough, or all four Finding kinds?
3. Is it acceptable that every simulated run then needs Schema Archaeologist's app-state adapters, in memory in tests and PostgreSQL in the demo?
4. Should this wait for a real external pipeline (#77) so the step has a purpose?

## Resolution

Decided 2026-12-06: the maintainer accepted the Recommendation above as written.

- **Option C: defer.** No Schema Archaeologist check step is added.
- If it is taken up later, option A on one detector class (broken references), with the report stating whether AC@k changes.
- **Build order across tickets 214-220** (issues): #85, #84, #76, #82, #78, #75, #83.

**Note, 2026-12-24.** The maintainer took up option A, for broken references only, as the second point above allows.

- **Built:** `autopsy simulate` and `autopsy eval` take `--check-step`, off by default. After each join Job, Schema Archaeologist analyses the tables that the Job read and wrote, with its in-memory adapters. Its `orphaned_values` Findings go on the Job's output as the `dataFoundry_brokenReferences` facet ([ADR 0024](../docs/adr/0024-a-check-step-reports-broken-references-in-our-own-facet.md), proposed). This answers question 3: no app database is needed, also not in a demo.
- **AC@k does not change,** as expected. On the 126 development cases and 15 healthy controls, step off and step on: AC@1 1.00 and 1.00, AC@3 1.00 and 1.00, false-positive rate 0.00 and 0.00, class accuracy 0.976 and 0.976, and 88 s and 213 s for the whole evaluation. No single case or control differs. Both rates were already at 1.00, so the benchmark could not have shown a gain.
- **The only gain is the one named above:** the Evidence names the Schema Archaeologist claim, in all 18 broken-reference cases. The claim is always on a Suspect downstream of the cause, which the ranker discounts to below the threshold. So it is in `investigation.json` and the API, but no page, no CLI output and no Narration shows it.
- **Found while building:** with Schema Archaeologist's default containment floor of 0.9, no broken-reference case gets a Finding, because the broken values hide the Relationship itself. The step sets the floor to 0.01 through the public `RunConfig`.
- The full result is in [EVALUATION_STRATEGY.md](../docs/EVALUATION_STRATEGY.md#the-check-step-issue-83).
