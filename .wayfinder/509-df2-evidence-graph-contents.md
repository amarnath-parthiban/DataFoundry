---
id: "509"
title: What the Evidence Graph holds, and where it stops
labels: [wayfinder:grilling]
status: open
assignee:
parent: "500"
blocked_by: ["501", "507"]
---

## Question

Which things and links are in the Evidence Graph, and what is refused?

- Settled by map 500: it holds only what DataFoundry inferred, observed or was told in a Verdict. Ownership, policies and dashboards are imported or left out. Rule 12 stays.
- Go through the proposal's twelve entity kinds (sources, assets, applications, pipelines, relationships, consumers, contracts, people, policies, events, evidence, decisions) and mark each: in, imported, or out.
- Its relation to `SchemaGraph` version 1 (ADR 0020), which covers one source and one run and is computed, never stored: does the Evidence Graph extend it, combine several, or replace it?
- Whether it spans DataSources, and what a link between two sources needs as Evidence.
- Whether an imported fact is a declared fact, or a third origin beside declared and inferred.
- The name. `GLOSSARY.md` already defines SchemaGraph, so the two terms need a clear difference.

Record the terms in `GLOSSARY.md` and the boundary in an ADR.
- Settled by [What fits in Phases 0 to 2](507-df2-scope-and-budget.md): links between two sources are not in Phases 0 to 2. The question left is only whether the graph's shape must leave room for them.

Needs the maintainer's decision: the boundary, and whether it spans sources.

## Waits for

- [Prior art for metadata graphs with history and evidence](501-df2-metadata-graph-prior-art.md)
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md)
