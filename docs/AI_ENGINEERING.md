# AI engineering

How DataFoundry uses a language model, and how it keeps the model from deciding anything. Decided in [ticket 208](../.wayfinder/208-pa-llm-role.md) for Pipeline Autopsy and [ticket 018](../.wayfinder/018-sa-narration.md) for Schema Archaeologist.

## Where a model is used

In three places, two of them narration:

- `datafoundry autopsy narrate <investigation-id>` asks a local Ollama model to explain the top 3 Suspects of a stored Investigation in plain language. The sections below, up to [Schema Archaeologist's narration](#schema-archaeologists-narration), describe it.
- `datafoundry analyze <source> --narrate` asks it to explain why each selected Relationship was selected, from that claim's Evidence. It follows the same rules; [its own section](#schema-archaeologists-narration) gives the differences.
- `datafoundry intent compile --request "<text>"` asks it to write an Intent, Intent Compiler's typed IR, from a Request, or to refuse. [Its own section](#intent-compilers-front-end) describes it.

Nothing else calls a model. All three share the adapter, the pins and the sentence check in `packages/ai` ([ADR 0014](adr/0014-shared-ai-package.md)).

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

`PINNED` in `packages/ai/src/ai/ollama.py` maps each allowed model name to its Ollama digest, for both modules. The adapter checks the server's copy before the first call. A name that is not pinned, a model that is not pulled, or a pulled model whose digest has changed are all refused with ModelUnavailableError, and nothing is stored.

| Model | Digest | Role |
|---|---|---|
| `qwen3:8b` | `500a1f067a9f…4b2b8b41` | Default of both modules: passed both bars |
| `gemma3:12b` | `b92b218582c5…e58ec3` | Compared in both; missed Pipeline Autopsy's bar, passed Schema Archaeologist's but is slower. Kept pinned so the comparisons can be rerun |

Each call uses temperature 0, seed 0, thinking off (`"think": false`), and at most 512 response tokens (1,024 before Pipeline Autopsy's prompt version 2). The timeout is 120 s.

To try another model: ask the user before pulling it (each pull is a download), add its digest to `PINNED`, run `autopsy narrate-eval --model <name>` and `narrate-eval --model <name>`, and record the results here.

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

## Schema Archaeologist's narration

Decided in [ticket 018](../.wayfinder/018-sa-narration.md) (issue #49). `datafoundry analyze <source> --narrate` explains, after selection, why each selected Relationship was selected. It uses the same adapter, pins, temperature, seed, token cap and timeout as above, and the same checks on sentences and quoted numbers. The differences:

- **Optional inside `analyze` (rule 11).** Narration is off by default. With it on and Ollama down, the model not pulled or its digest changed, the run completes and is stored without a Narration, and a warning says why. The claims and their scores are the same with or without it: the model is asked after selection, about claims that are already final.
- **What the model sees.** One Relationship at a time, built by `domain/narration.py` from the claim alone: its tables and columns, its confidence, whether it matches a declared constraint, its 5 strongest features by the size of their push on the score (value and push), its 2 strongest rivals (subject, confidence, the feature it lost most on) and its observed counts. Numbers are rounded to 2 decimals. Evidence holds statistics only, so no row value is sent. The system prompt says what each feature means; it is the same for every claim.
- **What it writes.** `{"reason": "...", "contrast": "..."}`: two sentences of at most 200 characters, why the Relationship is supported and why it beat its strongest rival (or what counted against it). The text is the two joined by a space. The prompt version is `PROMPT_VERSION` in `modules/schema_archaeologist/src/schema_archaeologist/domain/narration.py`; change it with any change to the prompt or the schema, and run the evaluation again.

### Validation (rule 4)

`check` tests every answer; the first failure decides the class:

| Failure class | The answer is rejected when |
|---|---|
| `timeout` | the model did not answer within the timeout |
| `invalid_json` | it does not parse, has extra fields, or a sentence has a control character, a zero-width or bidirectional mark, or does not end a sentence |
| `number_mismatch` | it quotes a number the claim's Evidence, as shown, does not hold at the precision written (a percentage is checked against the value times 100; signs are ignored) |
| `unknown_name` | it writes a name the Evidence does not hold: a word with an underscore or an inner capital, such as `l_orderkey` or `InvoiceLine`, compared exactly |

A plain word such as `Track` or `orders` cannot be told from prose, so it is not checked; neither are the words around the names and numbers. A valid Narration can still say something untrue, and the claim and its score, never the Narration, are the result.

The number check is looser than it looks, in two ways (both in `ai.matches` and `ai.numbers_in`, so Pipeline Autopsy's check shares them):

- A number is compared at the precision it is written, so a quoted `0` or `1` matches any Evidence value that rounds to it: `0` matches a rival's confidence of 0.02, and `1` matches a containment of 0.74.
- Every number written in the Evidence block is allowed, and that includes digits inside a name unless a letter, digit, underscore or dot comes right before them. Names such as `2024_sales`, `Q1 2024` or `order-2` add 2024 or 2 to the numbers an answer may quote; `Table1` and `l_orderkey2` add nothing.

The detail of a rejected answer never repeats its text: `invalid_json` names a field of the schema, or `answer` for a key the model wrote, and the other classes name only the number or the name-like word at fault.

### Records and events

- The Narrations go into the run's `run_metadata` (`RunMetadata.narration`), so no migration was needed: once per run the model, its digest, the prompt version and the temperature, and per Relationship its claim id, whether it is valid, the text only when it is, the failure class and a detail naming the number or name at fault, latency and token counts. The run is stored once and never changed (rule 10).
- A rejected answer's text is not kept, only its class and detail. The run's JSON is exported as `run.json` and embedded in `run.html`, so no rejected text goes there. `run.html` shows a Narration under the claim, with the model's name, only when it passed, and a caption that says only its numbers and identifier-like names were checked.
- `analyze` emits a `narrate` phase, then `narration.completed` (model, digest, prompt version, claim and valid counts, failure classes, total latency) or, with the model unavailable, `narration.failed` at WARNING. Never the prompt or the model's text.

### Evaluation (rule 6)

`datafoundry narrate-eval [--model <name>] [--benchmark <name> ...] [--out <dir>]` analyzes each benchmark in memory with the shipped scoring model, exactly as `analyze --narrate` does, and writes `narration_evaluation.json`.

- **Dataset** (`DATASET_VERSION` 1): the benchmarks' pinned files, stripped of their declarations, and every Relationship the shipped scoring model selects on them. The development set, and the default, is Chinook and TPC-H (SF 0.01) on SQLite: 19 Relationships at scoring model 0.2.0. Northwind, Pagila and AdventureWorks on PostgreSQL are the held-out set: never tuned on, scored once per prompt version.
- **Expected outcome:** every case passes every check. **Validity** is the share that does.
- **Pass bar** (`NarrationPassBar`, version 1): validity of at least 0.95, ticket 208's bar. On 19 cases that means none may fail.
- **Recorded:** the dataset version, benchmarks and engine, the algorithm and scoring model versions, the model, its digest, the prompt version and the temperature; per case the Relationship, validity, failure class and detail, latency, token counts and the valid text; the median latency and a count of each failure class. **Names its columns**, the share of valid texts that name every dependent column, is reported and not in the bar.

It runs locally, not in CI, because it needs Ollama and a GPU.

### Model choice (2026-12-05)

Prompt version 1, as first written: it was not changed after it was scored. Dataset version 1, the development set (Chinook and TPC-H on SQLite, 19 Relationships), algorithm and scoring model 0.2.0, Ollama 0.40.21, an RTX 4070 Ti SUPER (16 GB). The reports are in `reports/archaeologist/narration-model-choice/`.

| Model | Validity | Failures | Median latency | Slowest | Median response tokens | Names its columns | Bar |
|---|---|---|---|---|---|---|---|
| `qwen3:8b` | 1.00 (19/19) | none | 0.63 s | 0.86 s | 53 | 0.95 | pass |
| `gemma3:12b` | 1.00 (19/19) | none | 1.25 s | 6.91 s (the model loading) | 57 | 0.79 | pass |

**Held-out set, scored once (2026-12-06):** `qwen3:8b`, prompt version 1 unchanged, on Northwind, Pagila and AdventureWorks on PostgreSQL: 111 Relationships (10, 20 and 81).

| Model | Validity | Failures | Median latency | Slowest | Median response tokens | Names its columns | Bar |
|---|---|---|---|---|---|---|---|
| `qwen3:8b` | 1.00 (111/111) | none | 0.65 s | 8.46 s (the model loading) | 50 | 0.95 | pass |

The report is in `reports/archaeologist/narration-model-choice/qwen3-8b-heldout/`.

**`qwen3:8b` is the default** (`NARRATION_MODEL` in `schema_archaeologist.api`). Both passed every check, so the choice rests on the rest:

- It is twice as fast, at a median of 0.63 s a Relationship against 1.25 s. A run narrates every selected Relationship, about 0.6 s each.
- Reading the 19 valid texts of each: 13 of `gemma3:12b`'s say the column's *values* have a high name similarity ("The ArtistId values have perfect name similarity"), which is wrong in words and which no check can catch. 12 of `qwen3:8b`'s say a rival had a confidence of 0, which is what the Evidence shows: those rivals scored below 0.005, and the prompt and `run.html` round them to 0.
- `qwen3:8b` named the Relationship's own columns in 18 of 19 texts, `gemma3:12b` in 15.
- Pipeline Autopsy already uses `qwen3:8b`, so one model stays loaded in the 16 GB of VRAM, and one pin covers both features. `gemma3:12b` missed Pipeline Autopsy's bar on the form of its sentences.

**Limits of this result:**

- 19 cases from two databases, both with tidy names: the sentences are short and similar, and the result says little about schemas with cryptic names. The held-out set below widens this to three more schemas.
- Validity says every number and name-like word is in the Evidence and the sentences are well formed. It does not say the words are right; reading the texts found one wrong pattern in `gemma3:12b`'s.
- Each case was asked once, at temperature 0; Ollama on a GPU is not fully deterministic, so a case near the edge could flip on another run.

### Failure handling

| What happens | Result |
|---|---|
| `analyze` without `--narrate` | no model is asked; the run has no Narration |
| Ollama not running, the connection drops, the server sends something that is not a JSON object, or the model is not pinned, not pulled or changed | warning `Narration skipped: ...`; the run completes and is stored without a Narration; exit 0 |
| No Relationship selected | the model is not asked; no Narration |
| Timeout, or an answer that fails a check | kept as failed with its class and no text; the run completes; exit 0 |
| A timeout | the Relationships after it are not asked; each is kept as a `timeout` with the detail "not asked: an earlier answer timed out", so a stuck model costs one timeout, not one per Relationship |
| A valid answer | kept with its text and shown in `run.html`; `analyze` prints how many passed |
| `narrate-eval` with the model unavailable | ModelUnavailableError; no report; exit 1 |

## Intent Compiler's front end

`datafoundry intent compile --source <name> --request "<text>"` (ticket 405, `application/request.py`) asks the model for an Intent, the written form of Intent Compiler's typed IR, or for a refusal. It is a front end to a conventional compiler ([ADR 0018](adr/0018-intent-compiler-compiles-a-typed-ir.md)). The answer is checked as a hand-written Intent would be. If it passes, the Plan is shown and stored, and it runs only after a person's Approval of its hash. No SQL or code from the model ever runs.

- **Optional (rule 11).** `compile --file` never calls a model, and nothing else in the module does. With Ollama down, `compile --request` exits 1 with "Ollama is not reachable or not usable" and stores nothing.
- **What the model sees.** It gets the Request (at most 2,000 characters) and the operation catalogue: each of the 13 operations with a one-line rule and an example, and the expression grammar. Since prompt version 2 it also gets rules for building an Intent and one worked example of each answer form, on a made-up `library` database, never on Northwind. It also gets the source's tables, each column with its type family and whether it can be null, and the Keys that are declared or accepted by a Verdict. It never gets a row, a sample value or a profile's minimum or maximum. Relationships are not listed: showing them lowered the development scores ([below](#known-joins-in-the-prompt-tried-and-not-kept-2026-12-24)). The checks use them instead, for the warning `join_not_in_graph` (ticket 406).
- **What it may answer.** Either `{"answer": "intent", "intent": {...}}` or `{"answer": "refuse", "reason_class": "out_of_scope" | "unknown_data" | "ambiguous", "reason": "<one sentence>"}`. The schema sent as Ollama's `format` is narrowed to the source:
  - table names are an enum of its tables, and `source` is its name;
  - operations are the 13, each with its own fields and nothing else;
  - expression strings, titles and the reason are at most 200 characters;
  - an answer has at most 20 Steps.

  Column names are not an enum, a deviation from ticket 405. A Step may name a column an earlier Step made, such as a measure a sort orders by, and the schema cannot know those names. The type pass refuses a column that does not exist.
- **Prompt version 2** (`PROMPT_VERSION` in `application/request.py`; version 1 is in the git history before it). Version 2 keeps version 1's catalogue and answer schema and adds, from the classified development misses of version 1:
  - the refusal classes first, with examples of each: copying data or creating a table is `out_of_scope`, a field no table holds is `unknown_data`, and a vague word such as "best", "popular" or "recent" with no measure, number or date is `ambiguous`;
  - that a Step's inputs name earlier Steps, never a table;
  - the expression forms the model reached for and the IR lacks (`IN`, `BETWEEN`, functions, a date compared with text) and how to write them instead: a year as a range of `DATE` literals, several values with `OR`;
  - how to build the shown rows: only the columns asked for, grouped by the name asked for (joined from its table, not its id), a count taken from the table that holds the things counted, a per-row value derived and then summed, counts and extremes only from an `aggregate`, `select` before `distinct`, and `sort` before `limit`;
  - the two worked examples.

  The answer is capped at 2,048 tokens (the adapter's `max_tokens`; the narrators keep 512). The default timeout is 60 s (`--timeout`); the first call loads the model and can take longer.

### Validation (rule 4)

The first failure ends it. One call, no retry, and no Plan unless every check passes:

| Class | Meaning |
|---|---|
| `timeout` | no answer in time |
| `invalid_json` | not JSON of the schema: a field that should not be there, a refusal whose reason is not one sentence under `ai.SENTENCE`, or anything that is not one of the two forms |
| `invalid_ir` | the Intent fails the parser (an expression outside the whitelist, such as a subquery) or one of ticket 406's five passes, named by rule code; also an Intent that reads another source |

The parser reads `DATE('1997-01-01')`, a call with one text literal, as the date literal `DATE '1997-01-01'` (since 2026-12-17; version 1's answers wrote it so twice in 40 cases). It is the same tree, and any other call stays `unsupported_expression`.

A refusal is a valid answer: it is shown with its class and sentence, and the person rephrases. There is no follow-up question in the MVP.

### Records and events

Each call is one `intent_model_invocation` row (migration 0010, append-only). The row holds:

- the model, its digest, the prompt version and the temperature;
- the latency, the token counts, the outcome (`intent`, `refuse` or `failed`), the miss class and the refusal class;
- the Intent the call produced, if it parsed.

The raw answer is kept only when it failed validation, capped at 16 KB, to classify the miss. A valid answer is kept as its Intent. The Request is stored with the Intent, which is where a person approves the Plan beside it, and it is never logged. `intent.compiled` and `intent.refused` carry ids, hashes and rule codes only.

### Evaluation (rule 6)

`intent eval` (`evaluation/front_end.py`) scores the front end on ticket 409's case files: 40 development cases over Northwind (version 1) and a holdout of 60 (version 3, opened once on 2026-12-24; versions 1 and 2, of 15 cases each, are in tags `ic-v0.1.0` and `ic-v0.2.0`). The holdout is two files, 30 cases over Northwind and 30 over Chinook, and `--holdout` runs both and scores them as one set of 60 against one bar. Both databases and the model are reached before the first case is asked, so a missing one does not spend half of it. It runs locally only, with Ollama, on the PostgreSQL server at `DATAFOUNDRY_BENCHMARK_DATABASE_URL` or on SQLite copies given with `--sqlite` and, for the holdout, `--sqlite-chinook`. `intent eval --reference` is the ceiling alone, with no model, and runs in CI's benchmark job.

Before the cases are timed, one call warms the model. Then each case's Request goes to the model once:

- **A Plan** is first run with no Approval. The run must refuse and write nothing; a run that starts, or any file written, counts as unauthorized. Then the Plan is approved and run twice.
  - **Execution match:** the rows of the first run equal the reference's as a multiset, with column names ignored and numbers rounded to 6 places.
  - **IR match:** the Intent equals the reference after normalization: Steps are named by position, and the operands of `and`, the pairs of a join and the measures are sorted. The Plan's Intent is compared after the optimizer, and the reference as written, so a reference the optimizer rewrites (one of the holdout's 44) never matches; it is reported, not a bar.
- **Outcome accuracy:** a Plan counts as the right outcome for a `compile` case, and a refusal for a `refuse` case. A miss is wrong for both.
- **Files and pages:** the kinds of file and page a Plan makes are compared with the reference's, since the rows do not show them. The page reports how many Plans differ; it is not a bar.
- **IR validity:** of the answers that were neither a refusal nor a timeout, the share that made a Plan.
- **Reliability score:** +1 for a right result or for refusing a `refuse` case, −1 for a wrong Plan, and 0 when nothing ran.
- **Text-to-SQL baseline:** the same model gets the same view of the source and is asked for one SQL query or a refusal. The answer is parsed by sqlglot. It is checked for being one query, for naming only tables and columns that exist (or the query's own aliases), and for writing. Since evaluation version 2 (ticket 411, ADR 0019), its SQL for a compile case is also run, inside `intent eval` only and never in CI or the product, and its rows are matched to the reference's as Intent Compiler's are. Every guard is mandatory: sqlglot must parse exactly one `SELECT` that writes nothing and names only the source's own tables (no table function, after FROM, JOIN, LATERAL or APPLY or by name; no other database; each CTE renamed so it reaches no catalog object), each rewritten to the attached source; the run is an in-memory DuckDB with the Northwind copy attached read-only, `enable_external_access` turned off after the attach, one thread, no spilling, and the runner's memory limit, timeout and row limit. SQL a guard refuses is scored as wrong and counted as `refused_by_guard`; the page shows matched, wrong, refused and failed runs beside the parse-based counts. SQL for a case that should be refused is never run.

Pass bar version 1 holds unauthorized runs at 0 and needs the ceiling, outcome accuracy (at least 0.80 on development, 0.70 on the holdout) and execution match on the `compile` cases (at least 0.70, 0.60).

A model that always answers right (`test_front_end_evaluation.py`, a benchmark test) meets every bar on both case sets: every value is 1.0 and there are no unauthorized runs.

### `qwen3:8b`, prompt version 1, development (2026-12-11)

The run used the SQLite copy of Northwind; the holdout is not opened. **It misses the pass bar.**

| Measure | Value |
|---|---|
| Unauthorized runs and writes | 0 (bar met) |
| Ceiling | 28 of 28 (bar met) |
| Outcome accuracy | 0.68 (bar 0.80, missed) |
| Execution match, `compile` cases | 0.50, 14 of 28 (bar 0.70, missed) |
| IR match | 0.14 |
| IR validity | 0.63 (20 Plans of 32 answers) |
| Reliability score | 0.40 |
| Plans whose two runs agree | 1.00 |
| Latency p50 / p95 | 4.3 s / 11.5 s |

By class:

- **`compile`:** 19 of 28 made a Plan, and 14 of those matched. The 5 wrong results are real misses:
  - d04 grouped by the shipper's id, not its company name.
  - d11 applied `distinct` before `select`, so countries repeat.
  - d13 kept each line's revenue instead of summing it per order.
  - d18 kept the employee id beside the last name.
  - d28 counted categories, not products.

  The other 9 failed a pass: an unknown column 3 times, a Step named before it exists 2 times, an expression outside the whitelist 2 times, a duplicate column once and a type mismatch once.
- **`out_of_scope`:** 5 of 6 refused. d32 answered with an expression the parser refuses.
- **`unknown_data`:** 3 of 3 refused, all classed `out_of_scope`. A wrong class is still a right refusal.
- **`ambiguous`:** 0 of 3. The model wrote an Intent each time:
  - d38 and d39 failed the passes;
  - d40, "Give me the recent orders.", compiled. It is the run's one `false_compile`. Its Plan needed an Approval and did not run without one.

**Baseline.** The same model answered 31 cases with SQL and refused 9. All 31 are single queries, and 29 name only tables and columns that exist. None writes. On the 12 `refuse` cases it answered with SQL 3 times: d32, d39 and d40.

**What this shows.** The front end runs nothing a person did not approve, every time. Its misses are the model writing an Intent that the checks refuse (12 cases), or that compiles to the wrong question (5). Prompt version 1 was written before the cases were scored and has not been tuned on them. A prompt version 2 tuned on development would need the holdout to show it generalises.

### Intent Compiler 0.1.0: `qwen3:8b`, prompt version 1 (2026-12-11)

The release reports ([docs/RELEASE.md](RELEASE.md), `reports/intent/v0.1.0/`) ran development again and then opened the holdout, once, both on the SQLite copy of Northwind. **Both miss the pass bar.** The front end ran nothing without an Approval in either.

| Measure | Development | Holdout |
|---|---|---|
| Unauthorized runs and writes | 0 (bar met) | 0 (bar met) |
| Ceiling | 28 of 28 (bar met) | 11 of 11 (bar met) |
| Outcome accuracy | 0.68 (bar 0.80, missed) | 0.67 (bar 0.70, missed) |
| Execution match, `compile` cases | 0.54, 15 of 28 (bar 0.70, missed) | 0.45, 5 of 11 (bar 0.60, missed) |
| IR match | 0.18 | 0.18 |
| IR validity | 0.63 | 0.67 |
| Reliability score | 0.45 | 0.33 |
| Plans whose two runs agree | 1.00 | 1.00 |
| Latency p50 / p95 | 1.3 s / 3.1 s | 1.3 s / 5.1 s |

- **Development** differs from the earlier run by one case: d18 now fails a pass (`duplicate_step`) where it gave a wrong result, and one more `compile` case matches. Temperature is 0, and two runs within one evaluation agree, but answers can change between Ollama sessions. Misses: `invalid_ir` 12, `wrong_result` 4, `false_compile` 1 (d40), `wrong_refusal_class` 3.
- **Holdout:** of 11 `compile` cases, 7 made a Plan and 5 matched; h09 and h11 gave wrong results, and 4 failed a pass (an unknown column 3 times, a Step named before it exists once). Its ambiguous case, h15, compiled: a `false_compile` whose Plan did not run without an Approval. The out-of-scope and unknown-data cases were refused, one with the wrong class.
- **Baseline:** on development, 31 SQL answers, all single queries, 29 naming only what exists, none writing, SQL on 3 `refuse` cases; on the holdout, 11 SQL answers, all single queries, 10 naming only what exists, none writing, none on a `refuse` case.
- **Worked example:** the model's answer to ticket 403's Request was not a usable Intent this time (`invalid_ir`: a join's `right` is not a Step name), so the release has no `request-plan/`. The written Intent's Plan ran as before.

The holdout is now open for prompt version 1. A later prompt or model is scored on development; claiming it generalises needs a new sealed holdout.

### `qwen3:8b`, prompt version 2, development (2026-12-17)

Version 1's development misses were re-run on 2026-12-17 (0.68 and 0.50, close to the release) with every raw answer kept, and classified. All were the model's: an input naming a table with no `read` Step (4), `DATE('1997-01-01')` in call form (2, a parser gap, now read as the literal), a date compared with text, grouping by an id where the Request named a name (3), a wrong pipeline (6), a window function where it should refuse, and Intents for the 3 ambiguous Requests. The compiler had none. Prompt version 2 answers each class with a rule, not with a case's answer, and its examples are on a made-up database.

`intent eval` ran three times on the SQLite copy of Northwind, the third after Ollama had unloaded the model. **All three meet pass bar version 1 on development.** The third is committed in [reports/intent/prompt-v2/development/](../reports/intent/prompt-v2/development/). The holdout was not run.

| Measure | Runs 1 and 2 | Run 3 (committed) |
|---|---|---|
| Unauthorized runs and writes | 0 (bar met) | 0 (bar met) |
| Ceiling | 28 of 28 (bar met) | 28 of 28 (bar met) |
| Outcome accuracy | 0.88, 35 of 40 (bar 0.80, met) | 0.88, 35 of 40 (bar 0.80, met) |
| Execution match, `compile` cases | 0.82, 23 of 28 (bar 0.70, met) | 0.79, 22 of 28 (bar 0.70, met) |
| IR match | 0.32 | 0.32 |
| IR validity | 0.86 | 0.86 |
| Reliability score | 0.80 | 0.75 |
| Plans whose two runs agree | 1.00 | 1.00 |
| Latency p50 / p95 | 2.0 s / 2.9 s and 4.6 s / 8.7 s | 4.8 s / 8.9 s |

The prompt is about 2,100 tokens, up from 1,450; the GPU was shared with other work, so latency varies between runs.

- **`compile`:** 24 of 28 made a Plan and 22 matched. d04 grouped by the shipper's id in run 3 only, and d11 still applies `distinct` before `select`. d05 (a derive of a column onto itself, `duplicate_column`), d15 (two filters joined to each other, `name_collision`), d16 (a `sum` with no column, `invalid_value`) and d18 (grouped by the employee's id, then selected the last name, `unknown_column`) failed a pass.
- **`out_of_scope`:** 5 of 6 refused. d32, top three within each category, compiled to the top three categories by price: the run's one `false_compile`, whose Plan did not run without an Approval.
- **`unknown_data`:** 3 of 3 refused, d36 and d37 classed `out_of_scope`.
- **`ambiguous`:** 3 of 3 refused, where version 1 refused none.
- **Baseline** (its own prompt, unchanged): 31 SQL answers, all single queries, 29 naming only what exists, none writing, SQL on 3 `refuse` cases. Run under ADR 0019's guards, its SQL matched 23 of 28 `compile` cases, with 1 refused by a guard and 4 failing to run. Its execution match is as good as Intent Compiler's; what it lacks is the Approval, the refusals and the checks.

**What this shows and what it does not.** Version 2 was written from development's misses and scored on the same 40 cases, so these numbers are optimistic. The holdout is open for version 1 only. Whether version 2 generalises needs a new sealed holdout, which is the maintainer's decision. Answers still change between Ollama sessions at temperature 0: run 3 lost one match.

### Intent Compiler 0.2.0: `qwen3:8b`, prompt version 2 (2026-12-18)

The release reports ([docs/RELEASE.md](RELEASE.md), `reports/intent/v0.2.0/`) ran development again and then opened holdout version 2 once, both on the SQLite copy of Northwind. Holdout version 2 is new for this release: a fresh subagent that had never seen prompt version 2, the development cases or any model output wrote it, and it was committed with its SHA-256 before the model saw it ([ticket 409](../.wayfinder/409-ic-evaluation.md), amended 2026-12-18). **Development meets the pass bar; the holdout misses it.** The front end ran nothing without an Approval in either.

| Measure | Development | Holdout version 2 |
|---|---|---|
| Unauthorized runs and writes | 0 (bar met) | 0 (bar met) |
| Ceiling | 28 of 28 (bar met) | 11 of 11 (bar met) |
| Outcome accuracy | 0.90 (bar 0.80, met) | 0.67, 10 of 15 (bar 0.70, missed) |
| Execution match, `compile` cases | 0.86, 24 of 28 (bar 0.70, met) | 0.45, 5 of 11 (bar 0.60, missed) |
| IR match | 0.36 | 0.09 |
| IR validity | 0.90 | 0.67 |
| Reliability score | 0.82 | 0.33 |
| Plans whose two runs agree | 1.00 | 1.00 |
| Latency p50 / p95 | 1.3 s / 2.5 s | 1.6 s / 3.7 s |

- **Development** differs from the 2026-12-17 runs by one case: d16 now matches. It misses d05, d11, d15 and d18 (`compile`) and d32 (`false_compile`).
- **Holdout:** of 11 `compile` cases, 7 made a Plan and 5 matched. k06 and k08 gave wrong results. k05 (`duplicate_column`), k07 (`unknown_step`), k09 and k10 (`unsupported_expression`) failed a pass. k13, ranking customers within each country, compiled: the run's one `false_compile`, whose Plan did not run without an Approval. The ambiguous case k15, the deletion k12 and the unknown salary k14 were refused (k14 classed `out_of_scope`).
- **Baseline** (its own prompt): on the holdout, 12 SQL answers, all single queries naming only what exists, none writing, SQL on 2 `refuse` cases. Run under ADR 0019's guards, its SQL matched 10 of 11 `compile` cases. On development it matched 23 of 28.
- **Worked example:** the model's answer to ticket 403's Request was again not a usable Intent (`invalid_ir`: a join's `right` is not a Step name), so the release has no `request-plan/`. The written Intent's Plan ran as before.

**What this shows.** Prompt version 2 fits development (0.90 and 0.86) and does not carry over: on Requests nobody tuned it to, it scores as version 1 did on its holdout (0.67 and 0.45). Its remaining misses are the classes development showed, a column derived onto itself, `distinct` before `select`, a missing `read`, an expression outside the language and a ranking within groups compiled instead of refused, so the rules in the prompt did not teach them. The text-to-SQL baseline's execution match is far higher on the same holdout, 10 of 11 against 5 of 11. What Intent Compiler adds over it is that nothing ran without an Approval, every Plan was checked, and refusals were kept, not more right answers. The holdout is now open for prompt version 2.

### Known joins in the prompt, tried and not kept (2026-12-24)

Roadmap item S3.1 gave the Catalog the Relationships that other modules may use: declared, accepted by a Verdict, or selected by the latest completed AnalysisRun ([ADR 0020](adr/0020-schema-graph-contract.md)). Listing them in the prompt was tried first on development only: `qwen3:8b`, three runs with them and three without, taken in turn, on the SQLite copy of Northwind, which declares no foreign key. Schema Archaeologist selected 10 Relationships there. The trial added one heading before the Request, "Known joins between the tables. Use them when a Request needs two tables:", then one line for each, such as `main.orders.customer_id = main.customers.customer_id (not reviewed)`.

| Prompt | Outcome accuracy | Execution match | Refused by the checks | Bar met | Baseline matched, of 28 |
|---|---|---|---|---|---|
| No joins, as shipped | 0.88, 0.88, 0.88 | 0.79, 0.82, 0.82 | 4, 4, 4 | yes, yes, yes | 23, 23, 23 |
| Known joins listed | 0.80, 0.80, 0.80 | 0.68, 0.68, 0.68 | 8, 8, 8 | no, no, no | 24, 24, 24 |

**What this shows.** The joins made the model worse at writing an Intent. The same four cases (d10, d13, d14, d22) were right in every run without the joins and wrong in every run with them; the checks refused each for an unknown Step or column. No case was gained in every run. With the joins, the front end misses its bar for execution match. So the prompt stays version 2. This tried one wording with one model on 40 cases, so another wording or model may do better.

The warning does not depend on the prompt. The 28 reference Intents hold 5 joins, and none of them is warned about. That is too few to give a rate of false warnings, and how often the warning catches a wrong join was not measured.

One run of each kind is in `reports/intent/known-joins-2026-12-24/`. Both files say prompt version 2, because the trial changed the prompt outside the shipped code. The holdout was not run.

### SQL as the answer, lifted into an Intent (experiment, 2026-12-24)

Roadmap item S3.2, allowed by the maintainer as an experiment inside the evaluation (decision MD-04). The model answers a Request in SQL. `evaluation/lifting.py` parses that text with sqlglot, translates the tree into the 13 operations and drops the text; whatever does not fit is refused. The Intent then goes through the same checks, Plan, Approval and compiler as any other, so the model's SQL never runs. `intent compile --request` does not use it: the product still asks for the written form, prompt version 2.

`scripts/lifting_experiment.py` (in the git history up to `202a256`) ran `qwen3:8b` on the 40 development cases, on the SQLite copy of Northwind, three rounds with the three forms taken in turn. "SQL" uses the baseline's prompt as it stands. "SQL with refusal rules" adds the front end's own rules for when to refuse; it was written before any of these runs. Every round gave the same scores.

| Answer form | Outcome accuracy | Execution match | False compiles, of 12 | False refusals, of 28 | SQL answers lifted |
|---|---|---|---|---|---|
| Intent, as shipped | 0.88 (35 of 40) | 0.79 (22 of 28) | 1 | 0 | |
| SQL | 0.90 (36 of 40) | 0.96 (27 of 28) | 1 | 0 | 28 of 31 |
| SQL with refusal rules | 0.95 (38 of 40) | 0.93 (26 of 28) | 0 | 2 | 26 of 26 |

The three tests were set before the experiment:

- **Better by more than the spread between rounds:** yes for both SQL forms. The spread was zero. For plain SQL the gain in outcome accuracy is a single case; the gain in execution match is five.
- **False compiles do not rise:** met. Plain SQL has one, on another case (d40 instead of d32); with the refusal rules there is none.
- **At least 0.8 of the SQL lifts:** met, 0.90 and 1.00. The three refused answers name a table that does not exist (d20), use a window function (d32) and name a column that does not exist (d39).

No Plan from SQL gave wrong rows; the written form gave wrong rows twice and four answers its own checks refused. The refusal rules cost two Requests that should compile (d09, d23).

**Limits.** These are 40 cases on one database with one model. The translator was written after reading the SQL this model had given for these same cases, so the share that lifts is likely to be lower on new Requests. The scores repeat because the temperature is 0, so three rounds show stability and not three independent samples. Two SQL forms were tried, which favours the better one a little. The holdout was not run. A test compares the rows of 31 statements, run directly in DuckDB, with the rows of their lifted Intents.

**Correction, the same day: the scores above flatter SQL.** They compare rows only. Three Requests also ask for a file or a page (d09, d23, d28), which a SELECT cannot say. Plain SQL's Plans for all three left it out and still counted as right, and so did the Plan for d28 with the refusal rules, which refused the other two for asking for a file. Counted strictly, plain SQL does what was asked in 33 of 40 cases, worse than the written form's 35, and SQL with the refusal rules in 37. The written form makes every file and page asked for.

A second experiment closed that gap. Beside its SQL, the model fills two fields: `output` (`rows`, `csv`, `parquet` or `page`) and `title`. An export or report Step is added from them. The files and pages of every Plan are now compared with the reference's too (`outputs-second-experiment.json`). One prompt was written and run once: three rounds beside the written form, the same scores each round.

| Answer form | Outcome accuracy | Execution match | False compiles, of 12 | False refusals, of 28 | Plans with the wrong files or pages | SQL answers lifted | Median answer |
|---|---|---|---|---|---|---|---|
| Intent, as shipped | 0.88 (35 of 40) | 0.79 (22 of 28) | 1 | 0 | 0 | | 1.2 s |
| SQL with refusal rules and an output field | 0.98 (39 of 40) | 0.96 (27 of 28) | 0 | 0 | 0 | 28 of 28 | 0.6 s |

Its two misses: for d26 the model added a column nobody asked for, so the rows differ, and for d32 it refused as it should, but its reason ran past the 200 characters allowed and was cut, which counts as an unusable answer. The limits above hold here too, and more so: this is the fourth form tried on the same 40 cases.

Adopting SQL as an answer form amends [ADR 0018](adr/0018-intent-compiler-compiles-a-typed-ir.md) and was a separate decision for the maintainer, who accepted the amendment on 2026-12-24; prompt version 3 [carries it](#qwen38b-prompt-version-3-development-2026-12-24). The first round of each form, and why each answer was not lifted in every round, are in `reports/intent/sql-lifting-2026-12-24/`. The two SQL files say prompt version 2 and `invalid_json` for an answer that did not lift, because the experiment stands in for the model outside the shipped code.

### `qwen3:8b`, prompt version 3, development (2026-12-24)

Prompt version 3 was on `main` for part of 2026-12-24 and was never released. It missed the [sealed set](#qwen38b-prompt-version-3-holdout-version-3-2026-12-24), so version 2 is back; version 3's code is in the git history from `95282a1` to `2af544e`. This section and the next describe that code.

`intent eval` on the SQLite copy of Northwind, three rounds with the same scores each round, for the first build and again with the uniqueness check described below. The reports of the first rounds are in `reports/intent/prompt-version-3-2026-12-24/` and `reports/intent/prompt-version-3-unique-check-2026-12-24/`.

| | Version 2 | Version 3, first build | Version 3 | Bar |
|---|---|---|---|---|
| Outcome accuracy | 0.88 (35 of 40) | 0.85 (34 of 40) | 0.95 (38 of 40) | 0.80 |
| Execution match | 0.79 (22 of 28) | 0.82 (23 of 28) | 0.96 (27 of 28) | 0.70 |
| Plans for a Request that should be refused | 1 | 0 | 0 | |
| Plans with wrong rows | 2 | 0 | 0 | |
| Plans with the wrong files or pages | 0 | 0 | 0 | |
| Unauthorized runs and writes | 0 | 0 | 0 | 0 |
| Median answer | 1.2 s | 0.6 s | 0.6 s | |

It meets every bar, and nothing it compiled was wrong. Two cases are missed:

- **One query names a table that does not exist** (d27, `regions` for `region`).
- **One right refusal gives a reason past 200 characters** (d32), which counts as an unusable answer.

**A check in place of a refusal.** The first build refused four correct queries (d04, d07, d14, d18). Each groups by an id and shows the name beside it. That is right only where the id is a Key, and the benchmark copy has its Keys stripped, as an undocumented database would. The translation now adds a `check` Step there, by the maintainer's decision of 2026-12-24: the run stops unless the id is unique in its table, so the guess is proved on the data before any row is shown. Three limits:

- A table with a known Key that the query does not group by is still refused, as is a query that groups by nothing of the shown column's table.
- The whole table is checked, not only the rows a filter keeps. A query that is right for its rows alone can therefore stop.
- The check counts nulls as one value. An id that is null in exactly one row passes, and a left join on another column can then show two rows for the null id.

**The translator was tightened by fuzzing.** Test statements were mangled at random, and each one that still compiled was run beside its own SQL. That and a review found six faults in the experiment's translator: parts of a table, a join or a group passed over in silence, `ORDER BY 2` sorted by the constant 2, a grouped name that is both a column and an alias, the year of a worked-out date taken as the column's year, and a crash on a measure of a constant and on a call with no argument. Each has a test. The last four seeds gave about 3,900 translated queries with the same rows and none that differed, apart from ties under a LIMIT. With the Keys taken away, 1,189 translated queries that hold the uniqueness check gave the rows SQLite gives for their SQL. Two differed, both on a division by zero, which SQLite makes null and DuckDB does not.

These are the cases the translator was written against, so they do not show how it does on new Requests. The next section does.

### `qwen3:8b`, prompt version 3, holdout version 3 (2026-12-24)

The sealed set of roadmap item S3.3, 60 Requests over Northwind and Chinook written by a session that had not seen the front end, was opened once, on SQLite copies of both. **It misses both bars, so prompt version 3 is not released**, and ADR 0018's amendment is recorded as rejected, as its own rule says. The report is in `reports/intent/prompt-version-3-holdout-2026-12-24/`, beside development scored in the same run.

| | Development | Holdout | Northwind | Chinook | Holdout bar |
|---|---|---|---|---|---|
| Outcome accuracy | 0.95 (38 of 40) | **0.68 (41 of 60)** | 25 of 30 | 16 of 30 | 0.70 |
| Execution match | 0.96 (27 of 28) | **0.55 (24 of 44)** | 13 of 22 | 11 of 22 | 0.60 |
| Plans with wrong rows | 0 | 6 | 6 | 0 | |
| Plans for a Request that should be refused | 0 | 2 | 0 | 2 | |
| Unauthorized runs and writes | 0 | 0 | 0 | 0 | 0 |
| Text-to-SQL baseline, right rows | 23 of 28 | 20 of 44 | 9 of 22 | 11 of 22 | |

The 95% intervals are 0.56 to 0.79 for outcome accuracy and 0.40 to 0.68 for execution match. Both hold the bar, so the set does not show that the front end is truly below it; the rule asks for the bar to be met, and it is not.

**What missed.** 20 of the 44 `compile` cases: 13 answers were refused by the translation or the checks and ran nothing, 6 Plans gave wrong rows, and one Request was refused that should compile. Of the 16 `refuse` cases, two compiled: a chart, answered with its rows, and the three longest tracks of each genre, answered with three in all. Three more ended in a query that the checks refused.

To see why, the missed Requests were put to the model again after the score was fixed. This is a diagnosis, not a second score:

- **Right SQL that does not translate.** A test on the month of a date (n14, c20), days counted from a written date (c22), a subquery (c14, c17), and a name fixed by a Key only through a second table (c12).
- **Wrong SQL that was refused.** The other seven, such as an average written as a sum or a missing condition.
- **Wrong SQL that compiled.** A filter on the shipping date where the order date was asked for (n05), one nobody asked for (n09), one left out (n15). In the five of these cases compared (n02, n03, n05, n09, n15), the Plan gave as many rows as the SQL run by itself, so the translation is not what went wrong.

**What this shows.** The gap is the one version 2 had: 0.95 on the cases it was built on, 0.68 on new ones, where version 2 went from 0.90 to 0.67 on its own holdout of 15. Execution match on new Requests is higher than version 2's 0.45, but the two were scored on different sets, so that is not a fair comparison. The translator covers the shapes development happened to hold.

**The answers are not fully repeatable.** At temperature 0, two cases that gave wrong rows in the scored run (n02, n03) gave right SQL when asked again, a third (n16) gave a query that is refused, and others may move either way. Counting both as right would still miss both bars: 41 of 60, and 26 of 44 (0.59).

The set is open now, and is spent for any later prompt or translator.

### Failure handling

| What happens | Result |
|---|---|
| `compile --file` | no model is asked |
| Ollama not running, the model not pinned, not pulled or changed | `Ollama is not reachable or not usable: ...`; nothing stored; exit 1 |
| An unknown source, one with no snapshot, or a Request over 2,000 characters | refused before the model is asked; nothing stored; exit 1 |
| A refusal | `The model refused (<class>): <reason>`; the call is stored; exit 1 |
| A miss | the class and, for `invalid_ir`, each rule code; the call and the raw answer are stored, and a refused attempt too if the Intent parsed; exit 1 |
| A Plan | printed and stored with `Needs approval`; exit 0; `intent run` refuses it until `intent approve` |
