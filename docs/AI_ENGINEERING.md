# AI engineering

How DataFoundry uses a language model, and how it keeps the model from deciding anything. Decided in [ticket 208](../.wayfinder/208-pa-llm-role.md).

## Where a model is used

Only in one place: `datafoundry autopsy narrate <investigation-id>`. It asks a local Ollama model to explain the top 3 Suspects of a stored Investigation in plain language. Nothing else calls a model.

- **The ranking is the result.** The deterministic ranker (ticket 210) decides the Suspects and their order. The model narrates that ranking; it never re-ranks, and the Investigation is never changed. Re-ranking is a later, separate decision ([#85](https://github.com/amarnath-parthiban/DataFoundry/issues/85)).
- **Optional (rule 11).** Narration is its own command, run on an Investigation that already exists. `ingest`, `investigate`, `report` and `eval` never call a model. With Ollama down, `narrate` exits 1 with "Ollama is not reachable", and stores nothing.
- **Local only.** The model runs in Ollama on the same machine, at `127.0.0.1:11434` or `OLLAMA_HOST`. Nothing is sent to a hosted model.

## What the model sees

`root_cause/narration.py` builds the prompt from the top 3 Suspects at or above the threshold, and from nothing else:

- each Suspect's rank, node, failure class and score, the anomalous upstream nodes that explain it, and its upstream jobs' states;
- its 3 strongest observations: metric, subject, observed value, healthy median, robust z, score and detail;
- the number of healthy runs compared.

It never sees a row value, an OpenLineage `errorMessage` (only the detail "FAIL event with errorMessage"), an ExecutionEvent id, or a time. Events are named by short aliases (`e1`, `e2`, ...), which are mapped back to their ids after the answer is checked. Numbers are shown rounded to 2 decimals.

## Prompts are versioned

The system prompt, the user prompt's layout and the answer schema live in `modules/pipeline_autopsy/src/pipeline_autopsy/root_cause/narration.py`, under `PROMPT_VERSION`. Change the version with any change to them, and run the evaluation again. Every ModelInvocation records the version it used.

## Models are pinned by digest

`PINNED` in `infrastructure/ollama.py` maps each allowed model name to its Ollama digest. The adapter checks the server's copy before the first call. A name that is not pinned, a model that is not pulled, or a pulled model whose digest has changed are all refused with ModelUnavailableError, and nothing is stored.

| Model | Digest | Role |
|---|---|---|
| `qwen3:8b` | `500a1f067a9f…4b2b8b41` | Default: passed the bar |
| `gemma3:12b` | `b92b218582c5…e58ec3` | Compared; missed the bar. Kept pinned so the comparison can be rerun |

Each call uses temperature 0, seed 0, thinking off (`"think": false`), and at most 1,024 response tokens. The timeout is 120 s.

To try another model: ask the user before pulling it (each pull is a download), add its digest to `PINNED`, run `autopsy narrate-eval --model <name>`, and record the result here.

## Validation (rule 4)

The answer must be JSON in this shape:

```json
{"leading_cause": "<node>", "statements": [{"suspect": "<node>", "events": ["e1"], "finding": "...", "consequence": "..."}]}
```

Ollama gets the schema as the response format, narrowed to this prompt: exactly one statement per top Suspect, `suspect` and `leading_cause` limited to those nodes, `events` to the known aliases, and `finding` and `consequence` to at most 200 characters each. The model writes the fields in this order, so it cites before it writes prose (prompt version 2, [ticket 213](../.wayfinder/213-pa-narration-holdout.md)). The statement's text is `finding` and `consequence` joined by a space. Ollama is asked for at most 512 tokens, above the longest answer the schema allows; no `stop` option is set, because a stop string inside schema-constrained JSON can only cut the answer short. The model can still break the rules below, so `check` tests every answer before it becomes a Narration. The first failure decides the class:

| Failure class | The answer is rejected when |
|---|---|
| `timeout` | the model did not answer within the timeout |
| `invalid_json` | it does not parse, has extra fields, does not have one statement per top Suspect, or a `finding` or `consequence` has a control character or does not end a sentence (for example, it was cut off at the length cap) |
| `contradicts_ranking` | `leading_cause` is not the rank 1 Suspect |
| `unknown_citation` | a statement is about a node that is not a top Suspect, or cites an event that is not that Suspect's own |
| `number_mismatch` | a statement quotes a number that its Suspect's Evidence does not hold, at the precision it is written (a percentage is checked against the value times 100; signs are ignored) |

A rejected answer is still stored: the ModelInvocation keeps the raw answer and the reason, and the Narration is stored as failed, with no statements. It is never shown as an explanation. The check limits what a statement may cite and quote, not what its words claim: a valid Narration can still say something untrue in words. That is why the ranking, never the Narration, is the result.

## Records and events

- **ModelInvocation** (`model_invocation`): model and digest, prompt version, temperature, latency, prompt and response token counts, the raw answer (None on a timeout), whether it was valid, and the rejection reason.
- **Narration** (`narration`): the Investigation, the ModelInvocation, the checked statements with the real ExecutionEvent ids, and whether it is valid.
- Both are stored in one transaction, and both are immutable (migration 0004's triggers, rule 10).
- `narration.completed` and `narration.failed` carry ids, the model digest, the failure class, token counts and latency. They never carry the prompt or the model's text.

## Evaluation (rule 6)

`datafoundry autopsy narrate-eval --model <name> [--out <dir>]` narrates every benchmark case of ticket 206 with one model and writes `narration_evaluation.json`: 21 Failure scenarios × 2 magnitudes × seeds 0-2, 126 cases (108 before manifest version 2, [ticket 211](../.wayfinder/211-pa-symptom-first-cases.md)). Each case is ranked in memory, with no app database. With `--holdout` it narrates the narration holdout of [ticket 213](../.wayfinder/213-pa-narration-holdout.md) instead: the same 21 scenarios at seeds 301-303 and magnitudes 0.4 and 0.6, 126 cases. A prompt change is judged on the benchmark; the holdout is scored once per prompt version, and never tuned on.

- **Validity:** the share of answers that pass every check.
- **Agreement:** the share whose `leading_cause` is the ranker's top Suspect. An answer that does not parse counts as disagreeing. Because the schema limits `leading_cause` to the top Suspects, agreement is close to validity in practice.
- **Latency:** the median per call. Each case records its token counts and failure class, and the report counts each failure class.
- **Pass bar** (`NarrationPassBar`, version 1): validity of at least 0.95 and agreement of at least 0.95.

It runs locally, not in CI, because it needs Ollama and a GPU. Run it once per release and commit the report. The model choice below is in `reports/autopsy/narration-model-choice/`.

### Model choice (2026-12-05)

On the 108 cases of scenario manifest version 1. Prompt version 1, Ollama 0.40.21, an RTX 4070 Ti SUPER (16 GB):

| Model | Validity | Agreement | Median latency | Failures | Bar |
|---|---|---|---|---|---|
| `qwen3:8b` | 0.95 (103/108) | 0.95 | 1.07 s | 5 `invalid_json` | pass |
| `gemma3:12b` | 0.61 (66/108) | 0.61 | 2.27 s | 42 `invalid_json` | miss |

Every failure of both models was `string_pattern_mismatch` on a statement's text: the statement did not end a sentence (it was cut off at the length cap or left unfinished), or it held a control character. No answer contradicted the ranking, cited a foreign event or misquoted a number. `qwen3:8b` is the default.

### On scenario manifest version 2 (2026-12-05)

`qwen3:8b`, with the same prompt and pin, on the 126 cases of manifest version 2 ([ticket 211](../.wayfinder/211-pa-symptom-first-cases.md)): validity 0.94 (118/126), agreement 0.94, median 1.11 s, 8 `invalid_json`. **It misses the bar.** All 18 new `late_start` cases were valid. The 8 failures are among the original scenarios, whose failing runs now have other run ids, and so other event aliases and slightly other prompts. There they scored 100/108, against 103/108 before. The margin was one case, and noise of this size moves it. The report is in `reports/autopsy/narration-manifest-v2/`. Narration stays optional and its failures are stored as failed, so nothing shows an unchecked answer. Raising validity is a follow-up, not a change made by retuning on these cases.

**Limits of this result:**

- `qwen3:8b` passes by one case: 103 of 108, where 102 would miss.
- The prompt was tuned on seed-0 cases of this same set, and three changes were made: the schema narrowed to the prompt, a length cap, and an example statement. There was no held-out set for narration then, so the score may be optimistic. Ticket 213 adds one; see prompt version 2.
- The 108 cases come from one simulated pipeline. Real pipelines have other node names and metrics.

### Prompt version 2 (2026-12-05)

**Diagnosis of the 8 misses on manifest version 2.** Every miss was the first statement's text failing the end-of-sentence pattern. Asked again at temperature 0, 6 of the 8 failed again (Ollama on a GPU is not fully deterministic), and their raw answers were read, not logged. In 5, the model wrote its citations into the prose after the last sentence ("… downstream failures. events: e1"). In 1, it repeated "e2, e1," until the 600-character cap. In the original report, 3 of the 8 answers ran to 412-525 tokens against a median of 90, so runaway citation lists were likely more common there.

**Change, structural only** ([ticket 213](../.wayfinder/213-pa-narration-holdout.md)): `text` became two sentence fields, `finding` and `consequence`, of at most 200 characters each, joined afterwards. `events` now comes before them in the schema, so the model has already cited when it writes prose. The token cap fell from 1024 to 512. No `stop` option was set (see Validation). The system prompt changed only to name the new fields, to split its 40-word limit into 20 words per sentence, and to show the example in the new shape. Same model, pin, temperature and Ollama as above.

| `qwen3:8b`, prompt version 2 | Cases | Validity | Agreement | Median latency | Failures | Bar |
|---|---|---|---|---|---|---|
| Benchmark (seeds 0-2, magnitudes 0.25 and 0.75) | 126 | 1.00 (126/126) | 1.00 | 1.14 s | none | pass |
| Holdout (seeds 301-303, magnitudes 0.4 and 0.6), scored once | 126 | 1.00 (126/126) | 1.00 | 1.11 s | none | pass |

The first structural change reached the bar on the benchmark, so no further change was tried, and the holdout was then scored once. The reports are in `reports/autopsy/narration-prompt-v2/`.

**Limits of this result:** the holdout is the same simulated pipeline and the same 21 scenarios at other seeds and magnitudes, so it tests the prompt against new numbers and aliases, not against new kinds of failure. Validity says the answers were well formed, cited their own Suspect's events and quoted true numbers; it does not say the words are right. `gemma3:12b` was not run again on version 2.

## Failure handling

| What happens | Result |
|---|---|
| Ollama not running, or the connection drops | ModelUnavailableError; nothing stored; exit 1 |
| Model not pinned, not pulled, or its digest changed | ModelUnavailableError; nothing stored; exit 1 |
| No Suspect at or above the threshold | NarrationError ("nothing to narrate"); the model is not called |
| Timeout | stored as failed (`timeout`); exit 1 |
| An answer that fails a check | stored as failed with its class; exit 1 |
| A valid answer | statements printed to stderr, the Narration's id to stdout; exit 0 |
