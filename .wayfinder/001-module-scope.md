---
id: "001"
title: Module scope and order for 6 months
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: []
---

## Question

Given 10–15 hours a week for up to 6 months, should DataFoundry keep all five modules, or narrow to a flagship plus fewer? In what order? The blueprint plans five modules in 12 weeks; the module brief advises one polished project.

## Resolution

Capacity is 10–15 hours a week for up to 26 weeks (about 260–390 hours).

- **Flagship:** Schema Archaeologist. Its benchmark evaluation (precision, recall, calibration plot, ablation) is the portfolio centrepiece.
- **Order and budget:**
  1. Schema Archaeologist, about 110–130 hours, including the foundation it needs.
  2. Data Mirage, about 70–90 hours. It reuses Schema Archaeologist's profiling and relationship graph.
  3. Pipeline Autopsy, a stretch, built only if 1 and 2 finish with time left.
- **Deferred:** ContractBreaker (mostly wraps Schemathesis) and Intent Compiler (5/5 difficulty). Both stay in the vision and README, clearly labeled as planned.
- **One module at a time:** each must be evaluated and demoable (eval suite passing, demo recorded, docs written) before the next starts.
- **Reserve:** 20% of hours (about 50–75) for integration, the portfolio README, demo videos and slippage.
- **Foundation:** built only as Schema Archaeologist needs it. Code moves into `packages/` only when Data Mirage needs the same code. No up-front platform build.
