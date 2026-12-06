# 14. Asking a local model is shared in `packages/ai`

Date: 2026-12-05. Status: accepted.

## Context

Pipeline Autopsy narrates an Investigation with a local Ollama model pinned by digest (ticket 208). Its adapter, the reply and error types, and the checks on an answer's sentences and quoted numbers lived in the module. Schema Archaeologist now narrates its Relationships the same way ([ticket 018](../../.wayfinder/018-sa-narration.md), issue #49), and needs the same adapter and the same checks. Schema Archaeologist must not import Pipeline Autopsy, which depends on it. CLAUDE.md promotes code into `packages/` once two modules need it.

## Decision

The parts both modules need become the third shared package, `packages/ai` (import name `ai`):

- `ai`: `ModelReply`, `ModelUnavailableError`, the `Prompt` protocol (a system prompt, a user prompt and the answer's JSON schema), the sentence pattern, and the functions that find quoted numbers and match them against the numbers a prompt showed, at the precision written.
- `ai.ollama`: `OllamaNarrator`, the standard-library adapter for a local Ollama server, and `PINNED`, the one table of allowed models and their digests. A model is pinned once and both modules refuse any other.

Each module keeps what is its own: the prompt, its version, the answer schema, the checks of what an answer may cite or name, the records, and the evaluation with its pass bar. `ai` imports only the standard library, and no module or app (an import-linter contract). Each module's port for the model stays in that module, typed by its own prompt.

## Consequences

- One adapter and one pin table: a model's digest is checked the same way wherever it is asked, and re-pinning it is one change that needs both modules' evaluations to run again.
- Pipeline Autopsy's behaviour, prompt version and records are unchanged; its adapter tests moved to `packages/ai/tests`.
- A third caller, such as the embedding experiment's Ollama calls in `scripts/embedding_ablation.py`, can use the package when it becomes product code.
