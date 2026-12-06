---
id: "308"
title: ContractBreaker evaluation suite
labels: [wayfinder:grilling]
status: open
assignee:
parent: "300"
blocked_by: ["302", "303"]
---

## Question

How is ContractBreaker shown to work honestly? Decide:

- The benchmark: sample targets with a known list of injected defects (the brief: 'inject known defects, demonstrate discovery, reproduction and reporting'; three deliberately vulnerable APIs), and how defects are injected and recorded so ground truth is not written to suit the tool.
- Metrics: defect detection rate, false-positive rate, failure minimization ratio (the brief's 30 operations to 2), mutation coverage, run time.
- Baselines: Schemathesis with its defaults and no ContractBreaker layer, so the module has to add something measurable.
- Pass bars, miss classes, and a sealed set of defects not used while building.
- What runs in CI and what runs locally.

Needs the maintainer's decision: the pass bars, as they were for the earlier modules.
