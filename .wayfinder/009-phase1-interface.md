---
id: "009"
title: Phase 1 interface
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["001"]
---

## Question

For phase 1, is the interface CLI and API only, or is there a React UI from the start? What must the demo show?

## Resolution

Grilled 2026-11-28. Also resolves the map's "Demo plan" fog.

- **Surfaces:** the Schema Archaeologist MVP has two surfaces:
  - A CLI that calls application-layer use-case functions directly.
  - A self-contained static HTML report for each AnalysisRun.

  It has no FastAPI and no React. The use-case functions are the seam, so FastAPI can wrap them later without rework. A web app is out of scope for this map. It may come back as Schema Archaeologist polish if the 20% reserve allows, or when Data Mirage needs it. The reason is budget: a web app would likely cost 30–50 of Schema Archaeologist's 110–130 hours, taken from inference and evaluation.
- **CLI:** Typer, with the command name `datafoundry` (`df` clashes with Unix `df`). The verbs map to the glossary: `source add`, `snapshot`, `analyze` (creates an AnalysisRun), `report`, `verdict` and `eval`. Every command prints the IDs it creates.
- **Run report:** one offline HTML file plus a JSON export per AnalysisRun. It needs no server and no CDN. It contains:
  - A relationship graph drawn with vendored Cytoscape.js, with a confidence-threshold slider.
  - A detail panel per Key and Relationship: feature contributions, rejected rivals and why they lost, and whether the claim matches a declared constraint.
  - The Findings list.
  - Run metadata: algorithm version, config and timings.
- **Verdicts:** recorded with `datafoundry verdict accept|reject <claim-id> [--note]`. The report shows each claim's ID with a copyable command, and the next report shows recorded Verdicts. Verdicts never change scores, and the MVP does not retrain on them. (Amended 2026-12-06 by [ticket 017](017-sa-verdict-learning.md), issue #152: a rejected claim is not selected again in later runs of its DataSource; nothing retrains on Verdicts.)
- **Evaluation report:** `datafoundry eval` writes an HTML page next to its JSON report. The page shows:
  - Per-database and pooled precision, recall and F1 against both baselines.
  - The calibration (reliability) plot.
  - The ablation table.
  - A failure-class breakdown.
  - Pass-bar status.
- **Demo (60-second video):**
  1. Point `datafoundry` at a stripped Pagila; its table names read well on screen.
  2. Run `analyze`.
  3. Open the report: show the graph, then click one Relationship to show its Evidence and the rival it beat.
  4. Show an orphaned-values Finding on the dirty variant.
  5. Record a Verdict.
  6. Cut to the evaluation page: the calibration plot, the baselines beaten, and the AdventureWorks numbers.

  The README embeds a GIF of steps 3 and 6 and links sample reports, committed for a tagged release.
- **Amended 2026-12-05** ([A local HTTP API and web page over the use cases](019-local-http-api.md), issue #70): FastAPI and a minimal React page now wrap the use cases, read-only plus Verdict posts, on 127.0.0.1 only.
