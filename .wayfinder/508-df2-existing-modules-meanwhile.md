---
id: "508"
title: What happens to the four other modules, and to the unreleased work
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "500"
blocked_by: []
---

## Question

While discovery is built, what do Data Mirage, Pipeline Autopsy, ContractBreaker and Intent Compiler get?

- Freeze them (fixes only), or keep a share of the hours for them?
- Finished work on `main` that is not released: Schema Archaeologist's model trained on six databases (its release opens the sealed MusicBrainz holdout), ContractBreaker's replay with earlier requests (its release opens holdout version 2), and Data Mirage's date ordering. Release each before 2.0 work starts, or fold it in?
- DuckDB 2.0 came out on 2026-10-21, and the pinned version cannot open database files it creates ([ticket 504](504-df2-connector-and-lineage-inputs.md)). Support for 1.5 ends in March 2027. Does the upgrade come before the new discovery work?
- The open issues stay on hold: calibrated confidence for root causes (#78) and ambiguous requests (#188). Does anything in 2.0 change their conditions?
- Does Intent Compiler's gap (0.45 against 0.91 for the same model writing SQL, on the 0.2.0 holdout) wait for the semantic work, or is it an experiment of its own?
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md) plans no hours for these four modules. Any work on them comes out of the 20% reserve. It holds 5 hours for the DuckDB upgrade, near the start.

Needs the maintainer's decision: each release, and the freeze. Opening a holdout needs its own yes.

## Resolution

Decided by the maintainer on 2027-01-02, who took the recommendation made for this ticket as it stood.

- **The other four modules get fixes only** until Phase 2 is released. The plan holds no hours for more.
- **DuckDB 2.0 came first,** and is merged (#296).
- **Data Mirage's date ordering** is released now, as a release of its own.
- **ContractBreaker's replay** is released now as well. Its release opens holdout version 2, which still needs its own yes, so nothing is opened yet. The 120-second time bar is settled before that (MD-05).
- **Schema Archaeologist's model** is not released on its own. The sealed MusicBrainz holdout is kept to judge the 2.0 version.
- **Intent Compiler's gap** to the same model writing SQL waits. It is no experiment of its own for now.
- **#78 and #188 stay on hold.** Nothing in 2.0 changes their conditions.
