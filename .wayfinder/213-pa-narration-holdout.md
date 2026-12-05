---
id: "213"
title: A held-out set for Narration
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["208", "211"]
---

## Question

On scenario manifest version 2, `qwen3:8b` narrates 118 of 126 benchmark cases validly (0.94) and misses ticket 208's bar of 0.95. The prompt was already tuned once on seed-0 cases of that benchmark. Changing it again and scoring it on the same cases would overfit. How is a Narration change scored honestly?

## Known

- All 8 failures are `string_pattern_mismatch at statements.0.text`: the text does not end a sentence.
- Asked again at temperature 0 and seed 0, 6 of the 8 failed again. Ollama on a GPU is not fully deterministic, so a case near the edge can flip. In 5 of the 6, the model wrote its citations into the text after the last sentence ("… downstream failures. events: e1"). In 1, it repeated "e2, e1," until the 600-character cap.
- The ranker has its own holdout (ticket 210: seeds 101-105, magnitudes 0.4 and 0.6). Narration was never tuned or scored on it, but the ranker's holdout is scored once per release for the ranker, so it is not reused here.

## Resolution

Decided 2026-12-05.

- **A narration holdout:** seeds 301, 302 and 303, at the ranker's unseen magnitudes 0.4 and 0.6, with all 21 Failure scenarios of manifest version 2: 126 cases. `autopsy narrate-eval --holdout` runs it. Nothing is tuned on it.
- **Scored once per prompt version.** A change is tried and judged on the benchmark (seeds 0-2). When it is final, the holdout is scored once and the result is recorded in `docs/AI_ENGINEERING.md`, pass or miss. A miss on the holdout is reported; the prompt is not changed to fix it on the same holdout.
- **Structural fixes before wording.** First try changes to the answer's shape and the decoding limits, which do not depend on these cases' content: split `text` into two short sentence fields joined afterwards, put `events` before them, lower the token cap, set a `stop` option. Wording changes come only after those.
- The pass bar (`NarrationPassBar`, version 1) is unchanged and applies to both sets.

## Result

Prompt version 2 takes the first structural fix: `finding` and `consequence` (at most 200 characters each) after `events`, and a token cap of 512. No `stop` option: in schema-constrained JSON a stop string can only cut the answer short. `qwen3:8b` scored 126/126 on the benchmark, and then 126/126 on the holdout, scored once. Details and limits are in `docs/AI_ENGINEERING.md`; the reports are in `reports/autopsy/narration-prompt-v2/`.
