---
id: "405"
title: The front end: a written workflow language and the LLM
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "400"
blocked_by: ["404", "409"]
---

## Question

How does a request become IR? Decide:

- The written workflow language (the brief's small DSL): its syntax, whether it is a grammar of its own or the IR written as YAML or JSON, and its error messages. It is the way in when Ollama is down (rule 11).
- The LLM's job, if ticket 403 puts it in: natural language to IR only. What it is given (the request, the operation catalogue, the source's table and column names; never rows), and what it may not do (emit SQL or Python, invent a column, choose to skip approval).
- How its output is validated before it enters domain logic (rule 4): constrained to the IR's schema, then through the same validation passes as a written workflow, with nothing run until a person has seen the plan.
- What happens with an ambiguous request: the model asks a question, returns several candidates, or fails with a reason.
- The model, pinned by digest, and its prompt version; what `docs/AI_ENGINEERING.md` adds.

Needs the maintainer's decision: the language's syntax, and the model.

## Resolution (2026-12-11)

The maintainer chose YAML of the IR and `qwen3:8b` on 2026-12-11. The rest follows [401](401-ic-tooling-state.md), [404](404-ic-ir-operations.md), [406](406-ic-validation-permissions.md) and [409](409-ic-evaluation.md).

- **The written form is the IR as YAML**, read by `parser/`. It is the way in when Ollama is down (rule 11).
  - PyYAML, already in `uv.lock` (6.0.4), becomes a direct dependency of the module.
  - It is read with `safe_load` semantics, plus three refusals: anchors and aliases (no alias bombs), duplicate keys (PyYAML would silently keep the last), and files over 64 KB.
  - An expression may be written as a short string, such as `shipped_date > required_date`. sqlglot parses it as an expression and the parser turns it into ticket 404's tree. Any node outside 404's list is refused as `unsupported_expression`: a function other than `days_between`, a subquery, a cast or a wildcard. The string never runs: only the tree is kept.
  - The same Pydantic models then validate the result. There is no second language to keep in step.
- **Error messages:** a YAML error gives its line and column. An IR or type error names the Step, the field and the rule code (406). Examples ship with the module: the demo Intent and one small Intent per operation.
- **The model's job: a Request in, the written form out as JSON, or a refusal.** It never produces anything else.
  - **It is given:**
    - the Request, at most 2,000 characters;
    - the operation catalogue, each operation with a one-line description and a small example (a short domain description, which 402 found helps more than extra examples);
    - the source's table names, column names, type families and declared Keys and Relationships.

    It is never given rows, sample values or profile minimums and maximums.
  - **It answers** either `{"answer": "intent", "intent": {...}}` or `{"answer": "refuse", "reason_class": "out_of_scope" | "unknown_data" | "ambiguous", "reason": "<one sentence>"}`. The schema sent as Ollama's `format` is narrowed to the source, as the narrators' schemas are: table names are an enum of its tables, column names an enum of its columns, operations the 13, and expression strings and the reason at most 200 characters.
  - **It cannot:**
    - emit SQL or Python: no field holds code, and expression strings pass 404's whitelist;
    - invent a column: the schema and the type pass refuse it;
    - skip approval: no field marks a Plan approved or exempt, and a Plan from a Request always needs an Approval (406).
- **Validation (rule 4):**
  1. Ollama holds the answer to the schema.
  2. The answer is parsed.
  3. A refusal's `reason` must pass the shared sentence rule (`ai.SENTENCE`: no control, zero-width or bidirectional characters).
  4. An Intent goes through the parser and every pass of ticket 406, exactly as a written one does.

  The first failure ends it with a miss class from ticket 409. No Plan is made, and nothing runs. There is one call and no retry loop (ADR 0014). A Plan that passes is only shown: a person approves it before it runs.
- **Ambiguous Requests:** the model refuses with `ambiguous` and one sentence on what is unclear, and the person rephrases. There is no follow-up question and no list of candidates in the MVP. A clarifying dialogue is a later issue.
- **Model and prompt:**
  - `qwen3:8b`, pinned by digest in `packages/ai` and already the narrators' default, at temperature 0;
  - prompt version 1, a constant recorded with every answer;
  - a 60-second default timeout (`--timeout`).

  `gemma3:12b` stays pinned for comparison runs. Trying another model follows `docs/AI_ENGINEERING.md`: ask before pulling, pin the digest, run `intent eval` and record the result.
- **Rule 11:** `intent compile --file <intent.yaml>` never calls a model. `intent compile --request "<text>"` exits 1 with "Ollama is not reachable" and stores no Plan when Ollama is down. Ticket 410 names the commands.
- **`docs/AI_ENGINEERING.md` gains an "Intent Compiler's front end" section when it is built.** It records what the model sees, the schema, the checks, the records and events, and the evaluation results (409), in the same form as the narrators' sections.

Amended 2026-12-17 (prompt version 2): the parser reads `DATE('1997-01-01')`, a call with one text literal, as the date literal `DATE '1997-01-01'`. It makes the same tree, so the IR and its whitelist do not change; `DATE` with any other argument, and every other function but `days_between`, is still `unsupported_expression`. There is still one call and no retry loop.

Amended 2026-12-24 (prompt version 3, ADR 0018's amendment): the model answers with one SQL query and the kind of output asked for, or with a refusal, in place of the written form. The query is parsed, translated into the written form by `parser/lifting.py` and dropped; it is never run. A part that does not fit the operations is the new miss `not_lifted`. Where a shown column needs a Key that nobody knows, the translation adds a `check` Step that stops the run unless the grouped columns are unique. The schema no longer lists the tables, since SQL is one string: the translation refuses an unknown name. There is still one call and no retry, and every Plan still needs an Approval.

Amended 2026-12-24, later the same day: prompt version 3 missed both bars on the sealed set (ticket 409), so ADR 0018's amendment is rejected and the paragraph above no longer holds. Prompt version 2 and the written form are back, `parser/lifting.py` and the miss `not_lifted` are gone, and the schema lists the source's tables again.
