---
id: "002"
title: Tooling landscape check
labels: [wayfinder:research]
status: closed
assignee:
parent: "000"
blocked_by: []
---

## Question

What is the current state of the planned tools? Specifically: uv vs Poetry for a Python monorepo; SDV's current license and whether it suits a public portfolio repo; Schemathesis and the OpenLineage Python client (maintenance, API stability); which local Ollama models give reliable structured (JSON-schema) output on consumer hardware.

## Resolution

Findings: branch `research/tooling-landscape`, file [`research/tooling-landscape.md`](https://github.com/amarnath-parthiban/DataFoundry/blob/73e4ef5/research/tooling-landscape.md) (commit `73e4ef5`, never merged; pushed 2026-11-30 so the findings stay reachable).

- **Package manager:** use uv, not Poetry. It has native workspaces and a single lockfile, but is still 0.x and shares one `requires-python` across the workspace. Poetry has no native workspaces.
- **SDV:** Business Source License 1.1, not open source. A local portfolio repo is allowed. Keep it optional; permissive options are synthcity (Apache-2.0) or a custom FK-aware sampler.
- **Schemathesis 4.x (MIT) and OpenLineage client 1.x (Apache-2.0):** both are maintained, but minor releases change behaviour. Pin them and put them behind adapters.
- **Ollama structured output:** documented and stable, but open enforcement bugs remain. Pin the version. Candidate models for 16–32 GB are the qwen3 8b–32b sizes. Pick the default with an in-repo bake-off, using temperature 0 and Pydantic validation.
- **Not verified:** CI speed, model licenses.
