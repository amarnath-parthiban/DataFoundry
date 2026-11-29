---
id: "011"
title: Which model the demo analyzes Pagila with
labels: [wayfinder:grilling]
status: open
assignee:
parent: "000"
blocked_by: []
---

## Question

The model `analyze` ships with is trained on all five benchmark databases, Pagila included ([Persistence of snapshots, runs and results](010-persistence.md)). The demo ([Phase 1 interface](009-phase1-interface.md)) analyzes a stripped Pagila, so it shows a model scoring a database it was trained on. Should the demo use the leave-one-out fold model that excludes Pagila, use a non-benchmark database, or keep the shipped model and say so on screen?
