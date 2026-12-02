---
id: "202"
title: Prior art for root-cause ranking
labels: [wayfinder:research]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

## Question

How do existing tools and research rank root causes, and how are they evaluated?

- Data observability tools (Monte Carlo, Elementary, Datafold and similar): how they group failures into incidents and point at a cause.
- Root-cause analysis research for microservices and pipelines: methods (graph walks, causal discovery, anomaly timing), public benchmarks with injected faults, and metrics such as top-k accuracy (AC@k, Avg@k).
- How each tells a root cause from a downstream symptom.
- LLM-as-investigator prior art: what the LLM does, how its claims are checked, and how it is evaluated.

## Resolution

Researched 2026-12-02. Findings and sources are on branch `research/pa-rca-prior-art`, commit `252c7e8`, file `research/pa-rca-prior-art.md`, never merged. Some numbers came through summarising fetches; check the file's sources before quoting them.

- **Tools:** Monte Carlo, Elementary and Datafold group alerts by heuristics (shared lineage neighbourhood or run within a time window) and show cause as lineage, timelines and charts. None publishes accuracy. Datafold is a change-impact tool, not a cause ranker.
- **Benchmarks:** no public benchmark of injected pipeline failures and no peer-reviewed pipeline RCA method was found. RCAEval and OpenRCA cover microservices. Pipeline Autopsy must build its own benchmark, a large share of the budget.
- **Metrics:** AC@k (top-k recall), Avg@k (mean of AC@1..AC@k), and RCAEval's Chance@k and Lift@k.
- **Methods:** a 21-method comparison found no method best everywhere; simple n-sigma scoring was competitive and cheap. Causal discovery was weak and slow. Methods that use a known graph (CIRCA) fit a pipeline, whose lineage is known.
- **Cause versus symptom:** graph direction plus timing; a node that deviated before, and not only because of, its upstream nodes is a cause candidate. Evaluate with the real anomaly detector, not oracle failure times.
- **LLMs:** prior art uses the LLM to pick queries and write the explanation, checked only structurally (parses, cited evidence matches retrieved data, fixed answer vocabulary). LLM agents fail on propagated failures; OpenRCA's best model solved about 11% of cases.
- **Bearing on the MVP:** a deterministic ranker over lineage, timing and n-sigma anomalies, with any LLM limited to explaining or re-ranking stored Evidence and scored against the ranker without it. Tickets 203, 206 and 208 decide.
