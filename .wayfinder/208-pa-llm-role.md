---
id: "208"
title: The LLM's role
labels: [wayfinder:grilling]
status: open
assignee:
parent: "200"
blocked_by: ["203", "206", "210"]
---

## Question

What does the LLM do in Pipeline Autopsy, if anything? Decide:

- Its job: proposing hypotheses, choosing which evidence to gather next, narrating a ranking, or nothing in the MVP.
- How its output is validated before it enters domain logic (rule 4), and how ranking works with Ollama down (rule 11).
- What a ModelInvocation records, and how the LLM is evaluated against the suite (rule 6).
- What `docs/AI_ENGINEERING.md` must say.
