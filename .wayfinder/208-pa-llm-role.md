---
id: "208"
title: The LLM's role
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["203", "206", "210"]
---

## Question

What does the LLM do in Pipeline Autopsy, if anything? Decide:

- Its job: proposing hypotheses, choosing which evidence to gather next, narrating a ranking, or nothing in the MVP.
- How its output is validated before it enters domain logic (rule 4), and how ranking works with Ollama down (rule 11).
- What a ModelInvocation records, and how the LLM is evaluated against the suite (rule 6).
- What `docs/AI_ENGINEERING.md` must say.

## Resolution

Grilled 2026-12-02.

- **Job:** the LLM (Ollama) narrates an Investigation's top 3 Suspects in plain language over their stored Evidence. Optional, and it never changes the ranking; the deterministic ranker is the source of truth. Re-ranking is later (#85).
- **Validation (rule 4):** a Narration is structured JSON parsed by Pydantic, one statement per Suspect, each citing Suspect and ExecutionEvent ids. It is rejected if it fails to parse, cites an id not in the Investigation, quotes a number that doesn't match the Evidence, or names a leading cause other than the ranker's top Suspect. A rejected Narration is stored as failed, never shown as an explanation.
- **Without Ollama (rule 11):** narration is a separate command run on an existing Investigation; ranking never calls the LLM. With Ollama down the command fails with a clear message and nothing else changes.
- **Records:** a Narration is its own immutable record linked to its Investigation, which stays unchanged. Each call is a ModelInvocation: model name and digest, prompt version, temperature 0, latency, token counts, the raw response valid or not, and the rejection reason. `GLOSSARY.md` gains Narration.
- **Evaluation (rule 6):** over the 108 benchmark Investigations: validity rate, agreement with the ranker's top Suspect, median latency. Failure classes: invalid JSON, unknown citation, number mismatch, contradicts the ranking, timeout. Pass bar: validity at least 0.95 and agreement at least 0.95. Run locally, not in CI (it needs Ollama and a GPU); the report is committed per release.
- **Model:** chosen at build time by running that evaluation on 2 candidates that fit 16 GB of VRAM (qwen3 8B and one other), pinned by digest. Each pull is a download that needs the user's OK at that time.
- **`docs/AI_ENGINEERING.md`** is written when narration lands: prompts versioned in the repo, models pinned by digest, the validation rules, the evaluation and pass bar, failure handling, and what is sent to the model (only the Investigation's Evidence, never raw rows).
