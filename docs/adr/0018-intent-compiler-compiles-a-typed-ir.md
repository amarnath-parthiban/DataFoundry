# 18. Intent Compiler compiles a typed IR; the model never writes what runs

Date: 2026-12-11. Status: proposed. It becomes accepted when Intent Compiler's MVP is built and ticket 409's ceiling run passes. Decided in tickets [404](../../.wayfinder/404-ic-ir-operations.md), [405](../../.wayfinder/405-ic-front-end.md), [407](../../.wayfinder/407-ic-execution-safety.md) and [410](../../.wayfinder/410-ic-interface-persistence.md), from the research of [ticket 401](../research/401-intent-compiler-tooling.md).

## Context

Intent Compiler turns a person's Request into something that runs against their data. The usual shortcut is to ask a model for SQL and run it. That makes the model the author of what executes:

- a wrong or hostile answer reads, writes or exports what nobody approved;
- validating free SQL after the fact is a parser problem with no end.

Rule 11 also requires the module to work with Ollama down, so the model cannot be the only way in.

Ollama can hold a model's answer to a JSON schema, but it accepts no other grammar (ticket 401).

## Decision

- **The IR:** a workflow is an Intent, a frozen Pydantic v2 model of 13 typed Operations whose Steps name earlier Steps. Expressions are trees of a fixed set of nodes. Its JSON Schema is the only thing the model is held to.
- **The model's role:** it produces only the written form of that IR (or a classed refusal), with a schema narrowed to the source. Its answer goes through exactly the passes a hand-written YAML Intent does. Expression strings in the written form are parsed into the whitelisted tree and never run.
- **The compiler:** it builds one SQL statement per Step as sqlglot expression objects from the checked IR, in DuckDB's dialect. Names are quoted identifiers and literals are typed. sqlglot is pinned to its locked major version, and golden tests fix the SQL of each operation.
- **The runner:** it runs the compiled Steps on an in-memory DuckDB with the source attached read-only through `source_access` (ADR 0006), deterministically and within memory, time and row limits. It publishes outputs only after every Step succeeds.
- **The boundary:** no SQL or code written by a model runs at any stage, in the evaluation included.

## Consequences

- What can run is limited to what the 13 operations can express. A Request outside them is refused, not approximated.
- The Plan a person approves is rendered from the IR by the compiler, and the Plan that runs is matched to it by hash, so the model cannot word a Plan to mislead.
- The evaluation's text-to-SQL baseline cannot be scored by its results (ticket 409; issue #190). Amended by [ADR 0019](0019-evaluation-runs-baseline-sql-under-guards.md): the evaluation may run it under named guards.
- Moving from DuckDB to another engine changes the compiler's dialect and the runner, not the IR or the front end. Replacing the model changes the front end only.
- The IR is stored with `schema_version`. Changing an operation means a new version that readers of older stored Intents still accept.

## Amendment: the model may answer in SQL, which is translated and never run

Date: 2026-12-24. Status: **rejected on 2026-12-24 by its own second release condition.** The maintainer had accepted it the same day (decision MD-04) for the build only. Prompt version 3 met the first condition and missed both bars on the new sealed set: outcome accuracy 0.68 (bar 0.70) and execution match 0.55 (bar 0.60), on 60 Requests over two schemas ([AI_ENGINEERING](../AI_ENGINEERING.md)). Version 2 stays the front end, and version 3's code was taken out of `main` the same day; it is in the git history from `95282a1` to `2af544e`. The rest of this section is kept as it was accepted.

**Why.** The model knows SQL far better than this project's written form. On the 40 development cases, three rounds with the same scores each round (roadmap item S3.2, [AI_ENGINEERING](../AI_ENGINEERING.md)):

| Answer form | Right outcome | Right rows | Plans it should have refused | Requests refused that should compile |
|---|---|---|---|---|
| Written form, as shipped | 35 of 40 | 22 of 28 | 1 | 0 |
| SQL, with refusal rules and an output field | 39 of 40 | 27 of 28 | 0 | 0 |

Every Plan from both forms made the files and pages its Request asked for. SQL without the output field did not: a SELECT cannot ask for a file, and the scores, which compare rows, hid it.

**What changes.** One sentence of the decision above, on the model's role. It becomes:

> The model answers with one SQL query and the kind of output asked for (rows, a CSV or Parquet file, or a page, with its title), or with a classed refusal. The query is parsed, translated into the IR and dropped, and the output becomes an export or report Step. A query that does not fit the operations is refused. The Intent that results goes through exactly the passes a hand-written YAML Intent does.

**What does not change.**

- **The boundary holds:** no SQL or code written by a model runs at any stage of the product. The compiler still writes every statement from the checked IR, and the text it is given holds nothing of the model's query but names and literals that passed the checks.
- A person still reads and approves a Plan rendered from the IR, and the Plan that runs is matched to it by hash.
- The IR, the 13 operations, the YAML form and `intent compile --file` are untouched, so rule 11 holds.
- The model still sees names, type families and Keys, never a row or a value. There is still one call and no retry.

**Rules for the build.**

- **Refused by type.** The translator lists the parts of a query it knows. Any other part is refused by name: a window, a subquery in a condition, a UNION, a LIMIT without an ORDER BY, a second statement. It never searches the text and never guesses. The experiment's translator still guesses once: a column that is shown but not grouped is added to the grouping. The build does that only where the grouped columns hold a known Key of that column's table, so no group is split. Where the table has no known Key, as in an undocumented database, the translation adds a `check` Step: the run stops before any row is shown unless the grouped columns are unique in the whole table, before any filter. Anything else is refused. (The check was added on 2026-12-24 by the maintainer's decision, after the first build refused four correct queries of 28 for want of a Key.)
- **The output is a field, not SQL.** It is one of four values and a title. The title passes the checks an export folder or a report title passes today, and a file is still written only under `--out`, after an Approval.
- **One answer form.** Prompt version 3 replaces version 2; the written form is not kept as a fallback for the model, so there is one path to test and one to measure.
- **A new miss class, `not_lifted`,** names the part that did not fit, in the terminal and in the stored `ModelInvocation`. The column is free text, so no migration is needed. As today, the raw answer is stored only when it failed.
- **The translator moves** out of `evaluation/` into `parser/`, beside the YAML reader, since both make the written form. The `output` field and its prompt move with it. Its tests move too. They compare the rows of a statement run by itself with the rows of its Intent.

**New risk.** A wrong translation would give a valid Plan that does something other than the query said. Three things limit it: those row-by-row tests, refusal of anything unknown, and the person who approves the Plan. The Plan shows what will run, not the model's SQL, so the person judges the right thing. The threat model gains this risk when the translator is built.

**Before it is released.**

1. Prompt version 3 meets every bar on the development cases in three rounds, with no more false compiles than version 2, and every Plan makes the files and pages its reference does. `intent eval` reports that last count; whether it becomes a bar is a separate decision (MD-05).
2. It meets every bar once on a new sealed set of Requests (roadmap item S3.3). The translator was written after reading this model's SQL for the development cases, so those cases cannot show how well it does on new ones. Writing that set and opening it are separate approvals (decision MD-06).

If either fails, version 2 stays and this amendment is recorded as rejected.

**Costs.** A person cannot ask for the `check` operation, which stops a run when a rule breaks, in this form: from a Request only the translation's own uniqueness check is made, and the others stay available in YAML. No development case asks for one. So are several files or pages in one Request. The translator is about 500 lines to maintain, tied to sqlglot's tree as the compiler already is.

**Alternatives.**

- **Keep the written form only:** no new code, and six of 28 Requests keep failing.
- **SQL without the refusal rules or the output field:** it compiles a Request it should refuse and leaves out every file and page. Counted strictly it does what was asked in 33 of 40 cases, fewer than the written form.
- **Accept both forms and let the model choose:** two paths to measure, and no sign that it would choose well.
- **A larger model:** not tried. It would need a download and more memory than the pinned one.
