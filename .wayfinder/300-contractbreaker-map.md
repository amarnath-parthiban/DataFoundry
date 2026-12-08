---
id: "300"
title: ContractBreaker spec
labels: [wayfinder:map]
status: closed
---

## Destination

A build-ready spec for the ContractBreaker MVP: which contracts it tests, how it finds them, how it reuses Hypothesis and Schemathesis without building an engine of its own, what the LLM does, how it is evaluated, its interface and what it persists. Coding can start with nothing left to decide.

## Notes

- ContractBreaker is the planned module after Pipeline Autopsy; Intent Compiler follows it. [Module scope and order for 6 months](001-module-scope.md) deferred it, and the maintainer confirmed the order on 2026-12-05, now that Pipeline Autopsy has shipped. Opened from issue #79 on 2026-12-05; #79 closes when this PR merges (it asks only to open the map).
- Gate (decided 2026-12-02): "evaluated and demoable" means evaluated honestly, with misses reported and tracked. Earlier modules' known misses do not block this one.
- Budget: not set. Ticket 303 asks the maintainer for one; every later ticket is scoped to it.
- The original brief is in `docs/background/` (blueprint §4.3 and Phase 3, module brief §5). It is historical: the maps override it. Its core ideas stand: the module wraps Hypothesis and Schemathesis and does not replace them (rule 12: no custom fuzzing engine); the LLM proposes hypotheses and deterministic infrastructure decides pass or fail; the demo is a defect found, minimized and reported.
- Already fixed by earlier decisions:
  - CLAUDE.md rules 4 (validate LLM output), 6 (an evaluation suite for every AI-dependent feature), 8 (adapters), 9 (destructive actions need authorization), 10 (immutable records) and 11 (works without an LLM).
  - A module imports another module's `api` only, enforced by import-linter; code moves into `packages/` only when two modules need the code itself ([Module boundaries and shared packages](012-module-boundaries.md)).
  - Pin Schemathesis behind an adapter, because its minor releases change behavior ([Tooling landscape check](002-tooling-landscape.md)). An optional dependency is the precedent for a licence or weight concern ([The SDV question](105-dm-sdv.md)).
  - A shipped simulated subject with known ground truth is the evaluation pattern ([Pipeline Autopsy evaluation suite](206-pa-evaluation.md)); the LLM as an optional, validated, separately evaluated layer is the LLM pattern ([The LLM's role](208-pa-llm-role.md)).
- Facts that shape the questions (checked 2026-12-05 at `a3947c2`):
  - Hypothesis is in `uv.lock` as a dev dependency (6.170.24). Schemathesis, an HTTP client, a spec parser and Great Expectations are not, and `apps/` holds only the CLI: no FastAPI service exists.
  - `modules/` holds `schema_archaeologist`, `data_mirage` and `pipeline_autopsy`; `packages/` holds `report_kit` and `source_access`. Each module's `api.py` is its only import for others.
  - Schema Archaeologist's `api` exports snapshots, Claims (Keys and Relationships with Evidence), Findings and Verdicts; Data Mirage's exports SyntheticDatasets. Both are candidate sources of data contracts and test data (ticket 306).
  - GLOSSARY.md has no Contract, Check or Violation. Finding and Evidence are defined for Schema Archaeologist; Pipeline Autopsy has its own Suspect and Evidence.
  - Migrations `0001` to `0004` exist; the next is `0005`, applied only on request.
  - Unlike every earlier module, ContractBreaker would send requests to a live service, so target safety (ticket 310) is new ground for the threat model.
- Each grilling ticket is the user's decision. Tickets marked "Needs the maintainer's decision" cannot be settled from the repository alone: the budget, the dependencies, the data contract format, the LLM's place, the pass bars and the allowed targets. Record vocabulary in `GLOSSARY.md` and hard-to-reverse choices in `docs/adr/`.

## Order

1. Tickets 301 and 302 (research) in parallel: neither is blocked.
2. Ticket 303 (scope), which fixes the budget, the targets and API versus data.
3. Tickets 310 (target safety), 304 (contract formats), 305 (reuse of Hypothesis and Schemathesis), 306 (reuse of the earlier modules) and 308 (evaluation), in any order once 303 is closed; 304 and 305 also wait for 301, and 308 for 302.
4. Ticket 307 (the LLM's role), after 303, 305 and 308.
5. Ticket 309 (interface and persistence), after 304, 305 and 306.

## Decisions so far

The maintainer's decisions of 2026-12-06, recorded in each ticket, and the research of 301 and 302, closed on 2026-12-06 (issue #154). 303 and 308 closed on 2026-12-07; 304, 305, 306, 307, 309 and 310 on 2026-12-08. The map is closed: the MVP is ready to build.

- [Schemathesis, Hypothesis and data-contract tooling](301-cb-tooling-state.md): Schemathesis 4.35.0 (MIT) runs on Python 3.13 and Windows; pin it exactly, since minor releases change behaviour and its engine is not public; run its CLI behind an adapter and add only checks of our own; the lasting reproduction is the stored request. Recommends 303's defect classes and taking the regression test from Schemathesis's own report.
- [Prior art for contract testing and defect-injection benchmarks](302-cb-prior-art.md): published evaluations count faults per kind per endpoint on real services with no labelled defects; a small service of our own with recorded injected defects, a sealed holdout and the plain-Schemathesis baseline is the honest benchmark. Recommends what a result is and 308's dataset and first-guess pass bars.
- [303](303-cb-mvp-scope.md), closed: a budget of about 60 hours; API contracts only; six defect classes (five of Schemathesis's default checks and ContractBreaker's own method-semantics checks plus at most one declared invariant); a result is one record per check per operation with a minimized reproduction and a replay outcome, called a defect only after a Verdict; the regression test and CI report come from Schemathesis's own reports.
- [305](305-cb-reuse-hypothesis-schemathesis.md), closed: the pinned Schemathesis CLI behind a port; Schemathesis is a core dependency of the module (MIT-licensed), pinned, installed only when the module is built.
- [307](307-cb-llm-role.md), closed: no LLM in the MVP.
- [310](310-cb-target-safety.md), closed: a shipped sample service with injected defects, and a localhost URL behind an explicit flag, checked after name resolution, with no redirects followed; safe methods by default; 1,000 requests, 5 minutes and 10 requests a second by default against a user's service; credentials from a named environment variable, removed from every stored record and log.
- [308](308-cb-evaluation.md), closed: a FastAPI sample service with a versioned catalogue of injected defects (18 for development, a sealed holdout of 6, about 3 expected misses), the clean service as the false-positive control, plain `st run` as the baseline, and pass bar version 1.
- [304](304-cb-contract-formats.md), closed: OpenAPI 3.0 and 3.1 only; behaviour compared with the spec, no proposed contract written; each tested spec stored as an immutable, hashed Contract; the data contract format waits for data contracts.
- [306](306-cb-reuse-modules.md), closed: nothing taken from the earlier modules in the MVP; ContractBreaker's own Evidence and Violations; the Verdict concept reused in a table of its own.
- [309](309-cb-interface-persistence.md), closed: `datafoundry contract run|replay|report|verdict|eval`, a demo script, migration `0007` with four append-only tables, no credentials or response bodies stored, and [ADR 0017](../docs/adr/0017-contractbreaker-runs-the-schemathesis-cli.md) (proposed).

## Not yet specified

Nothing.

## Out of scope

- Specs for Intent Compiler (#80). It gets its own map.
- Changes to Schema Archaeologist's inference or Data Mirage's generation, and to Pipeline Autopsy. ContractBreaker only reads their `api`.
- A custom fuzzing or property-based testing engine, and a custom data catalog (rule 12). This is a permanent boundary, not a feature.
- Multi-tenant hardening (#81), and a web UI (#70).
- Features the tickets rule out are kept as GitHub issues in the "Planned for later" milestone and linked here as they are closed.
