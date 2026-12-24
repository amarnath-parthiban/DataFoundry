---
id: "020"
title: Analyzing databases larger than TPC-H SF1
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["007", "008"]
---

## Question

Issue #42. Ticket 007 sized the MVP for the benchmarks, up to TPC-H SF1. At SF1 the analysis takes 144 s on SQLite and 218 s on PostgreSQL at 0.2.0, with a 2.4 GB peak working set, and `infrastructure/probe.py` holds every touched asset in memory. How does an analysis reach databases larger than that: exact or estimated containment, and within which limits?

## Options

- **Sketches for the cheap rejects:** Bloom or MinHash containment estimates prune pairs before the exact probe.
- **Sampled containment with a bound:** an estimate with a confidence interval recorded as Evidence. The scoring model must be trained on the same estimator, or calibration breaks.
- **Spill to disk:** DuckDB spills (`temp_directory`, `memory_limit`) instead of holding copies in memory. Containment stays exact.

## Resolution

Decided by the maintainer on 2026-12-05 and 2026-12-06, recorded 2026-12-11 from issue #42.

- **Exact containment, with spill to disk.** No estimator, so the scoring model and its calibration are unchanged.
- **Order:** after #149 (derive Findings adds 44 s at SF1).
- **Memory limit:** an SF10 analysis peaks at 8 GB working set on one workstation.
- **Time budget:** 30 minutes for the whole SF10 analysis on SQLite, each phase's time published, as `scripts/latency.py` does at SF1.
- **Engines:** SQLite first; PostgreSQL measured at the release. *Measured ahead of it, on 2026-12-24; see below.*
- **Acceptance stays #42's:** SF10 within the limits above, and the same Keys and Relationships at SF1 with and without the new path, or the differences explained.

**Measured on 2026-12-24** at 7fd271a: SF10 takes 17.9 minutes on SQLite and on PostgreSQL, with a 5.2 GB peak on each. The scores at SF1 and SF10 equal 0.2.0's at SF1. The figures are in [EVALUATION_STRATEGY](../docs/EVALUATION_STRATEGY.md), "SF1 and SF10 on the current code". Every acceptance criterion of #42 is met.
