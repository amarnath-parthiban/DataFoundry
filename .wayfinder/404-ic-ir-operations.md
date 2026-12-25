---
id: "404"
title: The IR, its operations and its types
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "400"
blocked_by: ["401", "403"]
---

## Question

What is the intermediate representation? Decide:

- The operations: the brief asks for 10–15. Which ones (read, filter, join, aggregate, derive a column, sort, limit, validate, export, ask for approval, …), and what each takes and returns.
- The type system: table types with column names and types, read from the source's snapshot; scalar types; what a type error is (an unknown column, a join on incompatible types, an aggregate of a text column), and whether it is found before anything runs.
- The shape of a workflow: a straight sequence, or a graph (a DAG of operations), and how one operation names another's output.
- How the IR is versioned, stored and shown, so a stored workflow still reads after the IR changes (ticket 010's `schema_version` rule).
- The vocabulary: whether Pipeline Autopsy's Workflow and Job apply, or Intent Compiler needs its own terms (Intent, IR, Operation, Plan). Recorded in `GLOSSARY.md`.

Needs the maintainer's decision: the operation set.

## Resolution (2026-12-11)

The maintainer chose the 13 operations below on 2026-12-11. The rest follows the research of [401](401-ic-tooling-state.md).

- **Vocabulary**, recorded in `GLOSSARY.md`:
  - a **Request** is the words a person typed;
  - an **Intent** is what Intent Compiler compiles: one DataSource and an ordered list of Steps, written by hand or produced from a Request by the front end;
  - a **Step** is one named Operation with its inputs and arguments;
  - a **Plan** is an Intent checked against one SchemaSnapshot, optimized and compiled; it is what a person sees, approves and runs;
  - an **Approval** is a person's yes to one Plan;
  - a **PlanRun** is one execution of a Plan.

  Pipeline Autopsy's Workflow, WorkflowRun and Job keep their meaning: pipelines observed from outside. Intent Compiler's code and CLI do not call an Intent a workflow, so the two never share a name.
- **The IR is Pydantic v2:** frozen, unknown fields forbidden, and a discriminated union of Steps on the tag `op` (ticket 401). Its JSON Schema, from `TypeAdapter`, is the schema the front end's model is held to (ticket 405).
- **Shape:** `{schema_version: 1, source: <DataSource name>, steps: [...]}`.
  - Each Step has a unique `name` (letters, digits and `_`, starting with a letter) and its `op`.
  - Its inputs (`input`, or `left` and `right` for a join) name earlier Steps only. A `read` names a table of the source instead.
  - A reference to an unknown or later Step is an error, so every Intent is acyclic by construction: a DAG written in order. No loops, branches or parameters.
  - `export` and `report` are sinks. An Intent may have several sinks. The result shown is the output of the last Step that returns a table.
- **The 13 operations**, each taking a table and returning a table unless noted:
  1. `read`: a table or view of the source by its qualified name. Its type comes from the snapshot.
  2. `select`: keep the listed columns, in that order.
  3. `rename`: rename columns by a mapping.
  4. `filter`: keep the rows where a boolean expression is true. A null result drops the row.
  5. `join`: `inner` or `left` on pairs of key columns. The output is the left columns, then the right ones. A right key column with the same name as its left key is dropped. Any other shared name is a type error: rename or select first.
  6. `derive`: add one column from an expression.
  7. `aggregate`: group by columns, then named measures: `count` (rows), `count` of a column, `sum`, `avg`, `min` or `max`.
  8. `sort`: by columns, ascending or descending, nulls last. The compiler adds the remaining columns as tie-breakers, so the order is total (ticket 407).
  9. `limit`: the first n rows. Its input must be sorted.
  10. `distinct`: drop duplicate rows.
  11. `check`: `not_null` (columns), `unique` (columns), `row_count` (min and max) or `range` (a column between bounds). It passes its input through unchanged. A broken check stops the run (ticket 407).
  12. `export`: write the input as CSV or Parquet into a new folder. A sink. Amended 2026-12-24 ([ticket 414](414-ic-database-writes.md), issue #184): or as a new DuckDB or SQLite file there.
  13. `report`: an offline HTML page of the input, with a title. A sink.
- **Expressions are trees in the IR**, never text:
  - column references and typed literals (integer, decimal, text, boolean, date, null);
  - `+ - * /` and the comparisons `= != < <= > >=`;
  - `and`, `or`, `not` and `is_null`;
  - `days_between(a, b)` on temporal columns.

  No other functions, no subqueries and no raw SQL. The written form may write an expression as a short string that is parsed into the tree (ticket 405). The tree is what is stored and checked.
- **Types:**
  - A column's type is Schema Archaeologist's type family (`integer`, `decimal`, `float`, `text`, `temporal`, `boolean`, `uuid`, `binary`, `other`), read from the snapshot through its `api`, plus nullability (ticket 408).
  - Each Step's output type follows from its inputs' types and arguments. `count` is a non-null integer and `avg` a float. `sum` keeps an integer or decimal family. `days_between` gives an integer.
  - Arithmetic needs numeric families, ordering comparisons need two values of the same family, and equality needs comparable families. `and`, `or` and `not` need booleans.
- **Type errors are found before anything runs**, against the snapshot the Plan is built on. They include:
  - an unknown table, column or Step, or a duplicate Step name;
  - a join on incompatible families, or a name collision;
  - arithmetic or `sum` or `avg` on a non-numeric column;
  - a comparison of incompatible families;
  - `limit` without a sorted input;
  - a check on a missing column;
  - a sink whose input is not a table.

  Each error names the Step, the field and the rule broken. Semantic warnings (a join that multiplies rows, a filter that is never true) are ticket 406's.
- **Versioning (ticket 010):** every stored Intent and Plan carries `schema_version`. Stored rows are never rewritten; a reader accepts every version stored since the first release. An Intent is identified by the SHA-256 of its canonical JSON (sorted keys, no spaces). Two equal Intents therefore have one hash, and an Approval names the exact Plan it approved (ticket 406).
- **Shown** as numbered Steps in plain words: what each reads, keeps, computes and writes, and its output columns and types. Ticket 410 decides where.
