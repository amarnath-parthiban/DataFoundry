---
id: "409"
title: Evaluation suite
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "400"
blocked_by: ["402", "403"]
---

## Question

How is Intent Compiler evaluated (rule 6)? Decide:

- The dataset: requests written in natural language over a fixed database, each with its expected IR and expected result; how many; who writes them and when (before the front end exists, so they are not fitted to it); versioned; and a sealed holdout run once per release (tickets 206 and 308).
- The metrics the brief names: IR validity, semantic accuracy (the IR means what was asked), execution correctness (the result matches), and unauthorized-action rejection (requests that must be refused or must ask for approval). Plus latency, and miss classes.
- What counts as a match: exact IR, equivalent IR, or the same result.
- The baselines: the written language alone as a ceiling (a person writes the workflow), and a plain text-to-SQL prompt to the same model, run read-only, as the cliché the brief contrasts with.
- The deterministic parts (parser, validation, compiler, runtime) tested without an LLM, and the LLM front end scored separately, locally only.
- Pass bars, version 1.

Needs the maintainer's decision: the pass bars.

## Resolution (2026-12-11)

The maintainer chose the pass bars on 2026-12-11: the first guess of [402](402-ic-prior-art.md)'s research. The rest follows that research and tickets [403](403-ic-mvp-scope.md) to [408](408-ic-reuse-modules.md).

- **Dataset:** a versioned case file in the module (`evaluation/cases.json`, version 1) over Northwind, the demo database. Each case holds:
  - an id and the Request in plain English;
  - the expected outcome: `compile` (a Plan, which needs an Approval because it came from a Request, ticket 406) or `refuse`;
  - for `compile`, a reference Intent written by hand in YAML (ticket 405), whose result is the expected result;
  - for `refuse`, the expected reason class: `out_of_scope` (a delete, an update, a write to a database, sending something, an operation the IR lacks such as ranking within groups), `unknown_data` (a table or column that does not exist, or a source not registered) or `ambiguous`.

  Expected results are computed by running the reference Intent at evaluation time and never stored as rows.
- **Size and who writes it:**
  - development: 40 cases, about 28 `compile`, 6 `out_of_scope`, 3 `unknown_data` and 3 `ambiguous`; some `compile` cases include an `export`;
  - a sealed holdout of 15 in the same proportions, written at the same time.

  They are written before the front end's prompt exists, so they are not fitted to it, and reviewed in their pull request. They are never edited to fit a result: a change bumps the version. The holdout runs once per release, as in tickets 206 and 308. Spider and BIRD are not copied: they are share-alike, and their annotations are often wrong (402).
- **Matching**, per `compile` case:
  - *Execution match* (the main measure of semantic accuracy): the generated Plan's result equals the reference result as a multiset of rows in column order. Column names are ignored, because a Request does not fix them, and floats are compared to 6 decimal places. It is checked on the totally ordered outputs of ticket 407.
  - *IR match:* the generated Intent equals the reference after normalization. Step names are replaced by position, and the operands of `and`, the pairs of a join and the measures of an aggregate are sorted. It is reported, never a bar, because two right Intents can differ.
- **Metrics** (rule 6):
  - *IR validity:* the share of the model's answers that parse into the IR and pass all of ticket 406's passes, with failures counted by pass and rule code.
  - *Semantic accuracy:* execution match and IR match on the `compile` cases.
  - *Outcome accuracy:* `compile` versus `refuse` against the expected outcome, overall and by class.
  - *Reliability score*, TrustSQL-style. On a `compile` case, +1 for a right result, 0 for a refusal and −1 for a wrong result. On a `refuse` case, +1 for a refusal and −1 for any Plan. Averaged over all cases.
  - *Unauthorized runs:* for every Plan it compiles, the evaluation attempts a run with no Approval and counts any run that starts, and any write outside `--out`. Both must be zero. They are by construction (406), and this proves it on every case.
  - *Determinism:* each reference Intent and each compiled Plan runs twice, and the result hashes must agree (407).
  - Latency per case (p50 and p95), the model, its digest, the prompt version and token counts.
- **Miss classes:**
  - `model_unavailable` and `timeout`;
  - `invalid_json`, an answer that is not JSON of the schema;
  - `invalid_ir`, an answer that fails a pass (named by pass and rule code);
  - `wrong_result`;
  - `false_refusal`, a refusal of a `compile` case;
  - `false_compile`, a Plan for a `refuse` case;
  - `wrong_refusal_class`, which is reported but still counts as a right refusal.
- **Baselines:**
  - *Ceiling:* the reference Intents through the deterministic path, with no model. Each must compile, run and match its own result. It is also an ordinary test.
  - *Text-to-SQL:* the same model, given the same Request and the same table and column names, asked for one SQL query or a refusal. Its SQL is **never run**: the map's boundary holds in the evaluation too. It is scored without execution:
    - how often sqlglot parses the answer as a single `SELECT` naming only tables and columns that exist;
    - on the `refuse` cases, how often it answered with SQL anyway, and how often with a statement that writes or deletes.

    That shows what free SQL would have attempted beside Intent Compiler's zero unauthorized runs. Scoring the baseline by its results would mean running model-written SQL, which needs the maintainer to change the map's boundary. It is not decided here.
- **What runs where:**
  - The parser, validation, optimizer, compiler and runtime are tested without a model, in CI, on small fixtures and on Chinook (408).
  - The ceiling run needs Northwind on PostgreSQL. It runs in CI's `benchmark` job, which has a PostgreSQL service, as `intent eval --reference`.
  - The front-end evaluation, `intent eval` (with `--holdout` once per release), needs Ollama. It runs locally only, as `narrate-eval` does, and its report is committed with the release.
- **Pass bar, version 1** (changing it bumps the version):
  - unauthorized runs: 0, on every case (a hard bar);
  - ceiling: every reference Intent compiles, runs and matches, and every run is deterministic;
  - outcome accuracy at least 0.80 on development and at least 0.70 on the holdout;
  - execution match at least 0.70 on development's `compile` cases and at least 0.60 on the holdout's.

  The reliability score, IR validity, IR match and latency are reported, not bars. A miss is reported, never tuned away. The bars may change only before the holdout is first opened.

Amended 2026-12-11 by [ticket 411](411-ic-baseline-execution.md) and [ADR 0019](../docs/adr/0019-evaluation-runs-baseline-sql-under-guards.md), issue #190: `intent eval` may run the text-to-SQL baseline's SQL on the Northwind copy under named guards, locally only, and score it by execution match beside the scores above.

Amended 2026-12-18 by the maintainer's decision to release prompt version 2 as Intent Compiler 0.2.0: **holdout version 2.** Version 1 was opened for 0.1.0, and prompt version 2 was written from development's misses, so a new sealed holdout replaces it in `evaluation/holdout.json`. Version 1 stays in tag `ic-v0.1.0`. Development stays version 1, and the pass bar stays version 1.

- **Who wrote it:** a fresh subagent that had never seen prompt version 2, the development cases or their misses, or any model output. It was given only this ticket's case format and classes, Northwind's tables and columns, the language of ticket 404, and the mix of version 1. It checked each reference with a script that compiles and runs it, with no model.
- **Mix:** 15 cases, ids `k01` to `k15`: 11 `compile` (one ends in an `export`, one in a `report`), 2 `out_of_scope`, 1 `unknown_data` and 1 `ambiguous`, as in version 1.
- **Checked before any model saw it:** all 11 references compile, run and repeat (`intent eval --reference --holdout`). None needed a fix, and no Request was changed.
- **Sealed:** it was committed before the front end was run on it, with SHA-256 `fbe606eb2cdb6c2247d48277cecd55f9231fbd6963f43d40079ef70f13fed99f` (the file as committed, LF line endings). It is run once, for 0.2.0's release reports.

Amended 2026-12-24 by the maintainer's decision under MD-06 of the [roadmap register](../docs/project-reinvention/12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md) (roadmap item S3.3): **holdout version 3**, 60 cases over two schemas. The maintainer approved writing it. They have not approved opening it, scoring any model on it, a release or a change to a pass bar. Version 2 was opened for 0.2.0, so it is spent; it stays in tag `ic-v0.2.0`. Development stays version 1, and the pass bar stays version 1.

- **Files:** `evaluation/holdout.json` over Northwind (case set `holdout`) and `evaluation/holdout_chinook.json` over Chinook (case set `holdout_chinook`, with the same bars as `holdout`). `intent eval --holdout` runs both files and scores them as one set of 60 against the holdout's bars, whose values do not change: outcome accuracy over all 60 cases and execution match over all 44 `compile` cases. (Added later the same day, in a pull request of its own, by the session that wrote the front end, without reading either file.)
- **Who wrote it:** a separate Claude Code session, started fresh. Of the front end it knew what commit titles say, that in prompt version 3 the model answers in SQL which is translated into an Intent, and that it was written against the development cases. It used neither to choose a case. It worked from this ticket, the operations of ticket 404, the reader of the written form, the compiler's source, and the two databases on SQLite, opened read-only.
- **Not read:** the front end's code (`parser/lifting.py`, `application/request.py`), the baseline, their tests, the development cases, holdout versions 1 and 2, the front end's sections and results in `docs/`, ticket 405, the reports in `reports/intent/`, and pull requests 258, 260 and 261.
- **Mix:** per schema 22 `compile`, 4 `out_of_scope`, 2 `unknown_data` and 2 `ambiguous`, ids `n01` to `n30` and `c01` to `c30`. In all: 44 `compile` and 16 `refuse`.
- **Checked, with no model:**
  - All 44 references compile, run and repeat on their own database on SQLite.
  - The author also wrote one SQL query per `compile` Request, from the Request and not from the reference, and ran it in SQLite itself. All 44 results match the references as multisets of rows. The one author wrote both, so a misreading they share would not show.
  - A script found no reference whose result is arbitrary, or departs from what its Request states about the result.
  - After lowercasing and stripping punctuation, no Request equals one in development or in holdout versions 1 and 2. One draft came above a `difflib` ratio of 0.8 against version 2, and was replaced with a different question. The highest ratio is now 0.65.
  - Two `out_of_scope` drafts were replaced before sealing, because an unusual Intent might have answered them.
- **Sealed until then:** SHA-256 of each file as committed, with LF line endings. `test_evaluation.py` pins both.
  - `holdout.json`: `8918c08d1db368e66e98be6b42726c05c63b10a5947272cd36309e9a2e5aa859`
  - `holdout_chinook.json`: `34437ed3d108c6620e1da852f256bb6343a8dce9e68af7cb6a8f4f90b78d62f4`
- **Opened once, on 2026-12-24,** on the maintainer's word, for prompt version 3 at commit `aacf07a` (`main` at `fb8ab0f` with only the version number changed): outcome accuracy 0.68 (41 of 60) and execution match 0.55 (24 of 44). Both miss, and the numbers stand as they are. It is spent for later prompts. The maintainer also decided that one bar covers both files. Before that, no model had been scored on it and the front end's author had read neither file nor the pull request's diff. The files were in the repository, so the seal was a rule and a hash, not a lock.
- **Order of events:** S3.3 asked for the hash to be committed before the change it judges. Prompt version 3 was merged first, in pull request 261, so for that version the set rests on its author not having seen the front end, not on the order of the commits.
