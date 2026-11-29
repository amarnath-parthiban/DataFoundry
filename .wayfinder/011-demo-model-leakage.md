---
id: "011"
title: Which model the demo analyzes Pagila with
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: []
---

## Question

The model `analyze` ships with is trained on all five benchmark databases, Pagila included ([Persistence of snapshots, runs and results](010-persistence.md)). The demo ([Phase 1 interface](009-phase1-interface.md)) analyzes a stripped Pagila, so it shows a model scoring a database it was trained on. Should the demo use the leave-one-out fold model that excludes Pagila, use a non-benchmark database, or keep the shipped model and say so on screen?

## Resolution

Grilled 2026-11-28. Inputs: [Phase 1 interface](009-phase1-interface.md), [Persistence of snapshots, runs and results](010-persistence.md), [Schema Archaeologist evaluation](008-sa-evaluation.md). **Scoring model** is added to [GLOSSARY.md](../GLOSSARY.md).

- **Demo model:** the demo scores Pagila with the leave-one-database-out fold model trained on the other four databases. Both clean and dirty Pagila are held out of it, so demo confidences match the held-out Pagila numbers on the evaluation page.
- **Training provenance:** every scoring model artifact carries a `trained_on` list (database name and stripped-dump hash). Each AnalysisRun's config stores it with the model version, sha256 and coefficients. The run report's metadata shows "trained on", so an in-sample run is visible in any report.
- **Model selection:** `datafoundry analyze --model <path>`, defaulting to the shipped model.
- **Committed artifacts:** each tagged release commits the shipped model (trained on all five) and all five fold models as `sa-model-<version>-without-<db>.json`. Any benchmark database can be demoed honestly, and held-out numbers reproduce without retraining.
- **Sample reports:** the README's committed sample reports are clean and dirty Pagila runs scored by the Pagila fold model.
- **No leakage warning:** `analyze` does not try to detect in-sample runs (data-asset name matching would be fuzzy). Showing "trained on" is the disclosure.
- **"Fold model"** is an evaluation detail and stays out of the glossary.
