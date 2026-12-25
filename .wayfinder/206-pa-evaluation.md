---
id: "206"
title: Pipeline Autopsy evaluation suite
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["202", "203"]
---

## Question

How is root-cause ranking evaluated (rule 6)? Decide:

- The benchmark: which failures are injected, into which pipelines, how many scenarios, and how ground truth is recorded and versioned.
- Metrics (for example top-1 and top-3 accuracy, false-positive rate, evidence coverage, latency) and the pass bar.
- Baselines to beat (for example "blame the last failing job" or "blame the earliest anomaly").
- Failure classes for misses, seeds, a sealed holdout or not, and what runs in CI.

## Resolution

Grilled 2026-12-02.

- **Failure scenarios:** each of the 6 failure classes injected at 3 different nodes, one of them upstream of the fan-in: 18 scenarios. Each runs at a mild and a severe magnitude with 3 seeds, for 108 cases. Ground truth (scenario id, injected node, class, magnitude, seed) is a versioned JSON manifest shipped as package data.
- **Healthy noise:** healthy runs vary naturally, drawn from the seed (for example ±10% on row counts and small null-rate drift), so detection is not trivial.
- **Metrics:** AC@1, AC@3, Avg@3, Chance@3 and Lift@3; class accuracy when the node is right; false-positive rate on healthy runs investigated as controls (any Suspect above the threshold counts; ticket 210 sets the threshold); evidence coverage (the top Suspect's Evidence cites the injected node's events); latency per Investigation.
- **Baselines:** "blame the symptom" (the most downstream anomalous or failed node), "blame the earliest anomaly" by `eventTime`, and random ranking.
- **Pass bar**, versioned like Data Mirage's `PassBar`: AC@1 at least 0.70 and AC@3 at least 0.90; AC@1 beats every baseline; false-positive rate at most 0.10; median Investigation latency under 5 s. The numbers are a first guess; changing them bumps the version. A miss is reported, never tuned away.
- **Miss classes:** symptom chosen (downstream of the truth); sibling branch at the fan-in; wrong upstream node; anomaly not detected; evidence missing (unfinished or absent events).
- **Holdout:** sealed, using 5 unseen seeds and unseen magnitudes over the same scenarios, scored once per release.
- **CI and outputs:** the full benchmark without the holdout runs in CI if it stays under about 2 minutes. An evaluation command (proposed `autopsy eval`; ticket 209 fixes the name) writes `autopsy_evaluation.json` and an offline HTML page.
- `GLOSSARY.md` gains Failure scenario.

**Amendment (2026-12-25, status: accepted by the maintainer on 2026-12-25, roadmap item S4.3):** a second simulated pipeline, `chinook_marts`, has its own manifest (`scenarios_marts.json`, version 1): 21 Failure scenarios at three magnitudes, `slight` 0.05, `mild` 0.25 and `severe` 0.75. It has 4 late starts, 2 retries that lose rows, a shared dimension and a fan-out. It is scored with the same pass bar and never pooled with `chinook_daily`, whose manifest, events and results do not change. Its holdout was run once, for release 0.2.0, and misses the bar for false positives (`docs/EVALUATION_STRATEGY.md`).
