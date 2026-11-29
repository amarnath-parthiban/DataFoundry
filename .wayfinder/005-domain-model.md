---
id: "005"
title: Shared domain model and glossary
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["001"]
---

## Question

Which blueprint entities (Workspace, DataAsset, SchemaSnapshot, Finding, ...) exist from day one? What do they mean precisely? Record the result in GLOSSARY.md.

## Resolution

Definitions live in [GLOSSARY.md](../GLOSSARY.md). This records the scope and the departures from the blueprint.

- **Day-one entities:** Workspace, DataSource, DataAsset, Column, SchemaSnapshot, AnalysisRun, ColumnProfile, Key, Relationship, Finding, Evidence, Verdict, ModelInvocation.
- **Deferred** to the module that first needs them: DatasetVersion, DataContract, Workflow, WorkflowRun, Job, LineageEdge, ExecutionEvent, Incident.
- **Departures from the blueprint:**
  - A SchemaSnapshot covers a whole DataSource at a point in time, not one asset.
  - Profiles, inferred Keys and Relationships, and Findings belong to an AnalysisRun. A run reads exactly one snapshot and records its algorithm version and config, so re-analysis creates a new run.
  - Relationship and Key carry an origin (declared or inferred) and, if inferred, a confidence. An inferred relationship is not a Finding.
  - Evidence attaches to any inferred claim, not only to Findings.
  - Verdict (a human's accept or reject) is a separate record that never edits the claim.
  - Workspace exists as a single default.
  - DataAsset identity is its qualified name, so a rename creates a new asset. Column exists only within a snapshot.
