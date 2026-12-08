---
id: "307"
title: The LLM's role
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "300"
blocked_by: ["303", "305", "308"]
---

## Question

What does the LLM do in ContractBreaker, if anything? The brief says it generates test hypotheses and deterministic infrastructure decides pass or fail. Decide:

- Its job: proposing hypotheses (invariants, state sequences, likely edge cases from the spec), interpreting a failure, drafting a regression test, or nothing in the MVP.
- How its output is validated before it enters domain logic (rule 4): a hypothesis must be a typed, executable check that the deterministic runner evaluates, never code or SQL run as written.
- How the run works with Ollama down (rule 11): the deterministic checks and mutations must stand alone.
- The evaluation suite (rule 6): a versioned dataset, success criterion, model and prompt versions, latency and failure classes, and the question that matters, whether LLM hypotheses find defects the deterministic run misses.
- What `docs/AI_ENGINEERING.md` must add, and what is sent to the model (the spec and observed responses, never real rows).

Needs the maintainer's decision: whether the LLM is in the MVP at all.

## Maintainer's decisions (2026-12-06)

- **No LLM in the MVP.** The deterministic checks and mutations are the MVP. An LLM is considered later only if the evaluation shows defects the deterministic run misses, and then it gets its own evaluation suite (rule 6).

## Resolution (2026-12-08)

The maintainer's decision of 2026-12-06 above settles the ticket: no LLM in the MVP. The rest of the question (validation, Ollama down, the evaluation suite, `docs/AI_ENGINEERING.md`) applies only when an LLM comes in, which needs the evaluation of ticket 308 to show defects the deterministic run misses, and then a ticket of its own.
