---
id: "018"
title: Narration of Schema Archaeologist Evidence
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["007", "013", "208"]
---

## Question

[Schema Archaeologist MVP scope](007-sa-mvp-scope.md) kept LLM narration of Evidence out of the MVP (issue #49). Pipeline Autopsy has since shipped narration with a local Ollama model pinned by digest ([The LLM's role](208-pa-llm-role.md), [A held-out set for Narration](213-pa-narration-holdout.md)). Should Schema Archaeologist explain in plain language why a Relationship was selected, and if so: when is the model asked, which model, how is its answer checked and evaluated (rules 4 and 6), where is the Narration stored, and how does analysis work with Ollama down (rule 11)?

## Resolution

Decided by the maintainer on 2026-12-05, on #49.

- **Build it now.** Pipeline Autopsy's MVP has shipped, so the second LLM feature can start.
- **When:** during `analyze`, behind `--narrate`, off by default. Each selected Relationship is narrated after selection, before the run is stored. Nothing else depends on it: the claims, their scores and the report's other parts are the same with or without it. With Ollama down, the model not pulled or its digest changed, the run completes without a Narration and a warning says why (rule 11).
- **Model:** chosen by running the narration evaluation on both pinned local models, `qwen3:8b` and `gemma3:12b`, and kept pinned by digest as Pipeline Autopsy does. No model is pulled for it. The choice and its reasons are in `docs/AI_ENGINEERING.md`.
- **Storage:** with the run, in its `run_metadata` JSON document (`RunMetadata.narration`), so no migration is needed. The run is stored once and never changed (rule 10), so the Narration is as immutable as the run. A run without narration, and every run stored before this, has none.

Decided in building it (2026-12-05), within those decisions:

- **What the model sees:** one Relationship's Evidence at a time: its tables and columns, its confidence, whether it matches a declared constraint, its 5 strongest features by the size of their push on the score, its 2 strongest rivals and its observed counts. Numbers are rounded to 2 decimals. Evidence holds statistics only, so no row value reaches the prompt. Table and column names do: they are the subject of the explanation.
- **What it writes:** two sentences, `reason` (what most supports the Relationship) and `contrast` (why it beat its strongest rival, or what counted against it), of at most 200 characters each, in a JSON schema sent as the response format. This is the shape that fixed Pipeline Autopsy's misses in ticket 213.
- **Checks (rule 4):** an answer is rejected if it does not parse or a sentence does not end (`invalid_json`), it quotes a number the claim's Evidence does not hold at the precision written (`number_mismatch`), it writes a name the Evidence does not hold (`unknown_name`), or the model did not answer in time (`timeout`). A name is a word with an underscore or an inner capital (`l_orderkey`, `InvoiceLine`); a plain word cannot be told from prose and is not checked.
- **What is kept:** for each Relationship, the checked text only when it passed, else its failure class and a detail naming the number or name at fault, with latency and token counts, and once per run the model, its digest, the prompt version and the temperature. A rejected answer's text is not kept: the run's JSON is exported and embedded in `run.html`, and Pipeline Autopsy's raw-answer record (`model_invocation`) belongs to an Investigation. `run.html` shows a Narration only when it passed.
- **Shared code:** two modules now ask Ollama, so the adapter, the reply and error types and the checks on sentences and quoted numbers move to `packages/ai` (ADR 0014). Each module keeps its own prompt, schema and checks of what may be cited.
- **Evaluation (rule 6):** `datafoundry narrate-eval [--model] [--benchmark]` analyzes each benchmark in memory with the shipped scoring model, as `analyze --narrate` does, and writes `narration_evaluation.json`: dataset version, benchmarks, engine, algorithm and scoring model versions, model and digest, prompt version, temperature, each case's validity, failure class, latency and tokens, and the valid texts. The bar (`NarrationPassBar`, version 1) is validity of at least 0.95, the bar of ticket 208. Chinook and TPC-H on SQLite are the development set; Northwind, Pagila and AdventureWorks on PostgreSQL are scored once per prompt version and never tuned on. It runs locally, never in CI.

## Result

Run on 2026-12-05 with prompt version 1 as first written, on the development set (19 Relationships), Ollama 0.40.21:

| Model | Validity | Failures | Median latency | Names its columns |
|---|---|---|---|---|
| `qwen3:8b` | 1.00 (19/19) | none | 0.63 s | 0.95 |
| `gemma3:12b` | 1.00 (19/19) | none | 1.25 s | 0.79 |

`qwen3:8b` is the default: both pass the bar, and it is twice as fast, names the claim's own columns more often, does not describe column names as values (13 of `gemma3:12b`'s 19 texts did), and is the model Pipeline Autopsy already uses. Reasons and limits are in `docs/AI_ENGINEERING.md`; the reports are in `reports/archaeologist/narration-model-choice/`. The held-out PostgreSQL benchmarks (Northwind, Pagila, AdventureWorks; 111 Relationships) were scored once on 2026-12-06: validity 1.00, median 0.65 s, pass.

The security review of the pull request (2026-12-05) tightened the build without changing the prompt or the checks' classes: the adapter never uses a proxy, turns any unreadable server answer into `ModelUnavailableError`, and keeps `user:password@` out of its messages; an `invalid_json` detail names only the schema's fields; sentences may not hold zero-width or bidirectional marks (Pipeline Autopsy's too); after one timeout the remaining Relationships are not asked; and `run.html`'s caption says only numbers and identifier-like names were checked. The scores above came before these changes; none of the 38 answers had a timeout or one of the newly banned marks.
