---
id: "003"
title: Prior art for relationship inference
labels: [wayfinder:research]
status: closed
assignee:
parent: "000"
blocked_by: []
---

## Question

What algorithms and tools already infer primary keys, foreign keys and inclusion dependencies from data (for example SPIDER, Metanome, HoPF, and commercial tools)? What do they do well, where do they fail, and what gap could Schema Archaeologist credibly fill?

## Resolution

Findings: branch `research/fk-inference-prior-art`, file [`research/fk-inference-prior-art.md`](https://github.com/amarnath-parthiban/DataFoundry/blob/79b5db9/research/fk-inference-prior-art.md) (commit `79b5db9`, never merged; pushed 2026-11-30 so the findings stay reachable).

- **Three layers in prior art:** exact discovery (UCCs via DUCC/HyUCC for PK candidates; INDs via SPIDER, BINDER, MIND, FAIDA for FK candidates; packaged in Metanome and Desbordante), then ranking to drop spurious candidates (the Rostin et al. classifier, the Zhang et al. EMD randomness score, HoPF's joint PK/FK scoring), then human review. Products mostly stop at naming conventions.
- **Recurring failures:** coincidental overlap, inconsistent naming, PK-to-PK and transitive FKs, composite PKs swamped by spurious unary UCCs, exact-only matching, and search-space explosion for n-ary INDs.
- **Confidence:** the confidence scores I found were uncalibrated (classifier labels, ranks, summed heuristics). HoPF retrieves about 88% of PKs and 91% of FKs on its benchmarks and has no public code.
- **Gap:** a local, SQL-native Python pipeline in the HoPF style for PostgreSQL and SQLite. Each candidate carries per-feature evidence and its rejected alternatives. Add approximate inclusion and calibrated confidence. The benchmark evaluation (precision/recall, calibration plot, feature ablation) is the portfolio centrepiece. Use Metanome or Desbordante only as a test oracle (AGPL, Java).
- **Limits:** several papers were read through abstracts only. Informatica's docs were blocked, and no catalog vendor documents its key inference.
