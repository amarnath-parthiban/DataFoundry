---
id: "202"
title: Prior art for root-cause ranking
labels: [wayfinder:research]
status: open
assignee:
parent: "200"
blocked_by: []
---

## Question

How do existing tools and research rank root causes, and how are they evaluated?

- Data observability tools (Monte Carlo, Elementary, Datafold and similar): how they group failures into incidents and point at a cause.
- Root-cause analysis research for microservices and pipelines: methods (graph walks, causal discovery, anomaly timing), public benchmarks with injected faults, and metrics such as top-k accuracy (AC@k, Avg@k).
- How each tells a root cause from a downstream symptom.
- LLM-as-investigator prior art: what the LLM does, how its claims are checked, and how it is evaluated.
