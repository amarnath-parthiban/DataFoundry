---
id: "406"
title: Validation passes, permissions and approval
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "400"
blocked_by: ["403"]
---

## Question

What must a workflow pass before it runs, and who may let it run? Decide:

- The static passes, in order: well-formed IR, types against the source's snapshot, semantic checks (an aggregate with no grouping key, a join that would multiply rows, a filter that can never be true), and the permission check.
- The permission model: what a workflow may read and write, per source and per operation; where permissions are declared (a file, the app database); and the default (read-only, rule 9).
- Approval: which plans need a person's yes (every write or export, any plan from the LLM, plans over a size), how the plan is shown first, and how the yes is recorded so a run can show who approved it.
- What a refusal looks like: a named rule, the operation it stops, and no partial run.
- What `docs/THREAT_MODEL.md` adds: a workflow written by a model or by someone else, an approval obtained by a misleading plan, and exports that leave the machine.

Needs the maintainer's decision: the permission model and when approval is needed.

## Resolution (2026-12-11)

The maintainer chose the permission model and the approval rule on 2026-12-11. Terms are as in [404](404-ic-ir-operations.md) and `GLOSSARY.md`.

- **The passes, in order.** All of them run before anything touches data, and none calls a model. The first pass that fails stops compilation: no Plan is made and nothing runs.
  1. **Well-formed:** the Intent parses into the IR. A known `schema_version` and known operations, unique Step names, references to earlier Steps only, and expression trees of the allowed nodes.
  2. **Source and permission:** the source is a DataSource registered in the app database (Schema Archaeologist's registry, read through its `api`), and it has a snapshot. Every `read` names a table or view in that snapshot. Every `export` meets the rules below.
  3. **Types:** ticket 404's rules, against that snapshot.
  4. **Semantic checks:**
     - *Errors:* a `check` that can never pass, such as a `row_count` whose minimum is above its maximum, or a `range` with its bounds reversed.
     - *Warnings*, which never block and are shown in the Plan:
       - a `join` whose right-side columns are not a Key of that table (declared, or accepted by a Verdict), so it may multiply rows (ticket 408);
       - a `join` that follows no Relationship other modules may use, `join_not_in_graph` (roadmap item S3.1, 2026-12-24). The Relationships are the declared, accepted and selected ones of the source's latest completed AnalysisRun, read from its SchemaGraph ([ADR 0020](../docs/adr/0020-schema-graph-contract.md)). A source with no such run gets no warning, and neither do two columns that reference the same parent column, or rows joined back to their own table on the same column;
       - a `filter` that can never be true on declared nullability, such as `is_null` on a non-null column;
       - an `aggregate` with no grouping key, which returns one row;
       - Schema Archaeologist's Findings on a table the Intent reads (ticket 408).
  5. **Approval needed or not**, by the rule below. The result is part of the Plan.
- **Permissions:**
  - **Reads:** any table of a registered DataSource, always read-only, through the existing read-only connections (`docs/THREAT_MODEL.md`, rule 9). A `files://` DataSource covers CSV and Parquet files. Registering a source is the person's decision that DataFoundry's modules may read it. There is no per-table permission file in the MVP, and no production flag: the docs say to register a reader role on a non-production copy, as they already do.
  - **Writes:** `export` writes only into a new folder under the output root the person gives at run time (`--out <dir>`). The Step names one path component: no separator, no `..`, not absolute, and not a name Windows reserves. A folder that exists already is refused (rule 10). `report` writes only into the run's own report folder. Nothing writes to a database or to a source. Amended 2026-12-24 ([ticket 414](414-ic-database-writes.md), issue #184): an `export` may be a new DuckDB or SQLite file in its folder. Nothing writes to a source, or to a database that exists. Default with no `--out`: an Intent with an `export` is refused at run time.
- **Approval:**
  - **Needed** when the Plan came from a Request through the front end, or when it has an `export`. A hand-written Intent whose only outputs are the result and a report runs without one.
  - **Not the model's to decide:** the rule is computed from the Plan's origin and its Steps, and the origin is recorded by the path the Intent came in by, never read from the IR. The IR has no field that marks a Plan approved or exempt.
  - **Shown first:** `plan` renders the Plan from the IR itself, never from the model's text:
    - its numbered Steps;
    - the source and tables read;
    - what is written and where;
    - the warnings;
    - the output columns and types;
    - the Plan's hash.

    The Request is shown beside it as the person's own words, labelled as such.
  - **Recorded:** `approve <plan-id>` stores an append-only Approval with the Plan's hash, who approved it (the OS username, or `--by`, as Verdicts do) and when. A PlanRun of a Plan that needs approval refuses to start unless an Approval matches the Plan's exact hash, and the run records which Approval allowed it. A Plan compiled again, for example on a newer snapshot (ticket 407), has a new hash and needs a new Approval. Approval is given in the CLI only (ticket 410).
- **A refusal:**
  - It names its rule by a stable code, such as `unregistered_source`, `unknown_column`, `type_mismatch`, `export_folder_exists`, `approval_missing` or `approval_for_other_plan`, along with the Step and field and a message.
  - Names from the source are printed as plain text, as elsewhere.
  - It exits 1 and runs nothing. A partial run cannot happen, because every pass runs before execution. A failure during execution is ticket 407's.
  - The validation result, failed or passed, is stored with the attempt (ticket 410).
- **`docs/THREAT_MODEL.md` gains an Intent Compiler section when the module is built.** It records:
  - **Untrusted Intents:** an Intent from the model or from someone else's YAML file is untrusted input, checked by the same passes as one the person wrote.
  - **Misleading plans:** the Plan shown is rendered by the compiler from the IR, so a model cannot word it to mislead. Names in it are escaped like any untrusted name. The plan that runs is the plan approved, matched by hash.
  - **Exports:** an export copies source rows into a folder the person chose. That is the point of it, so treat the folder like the source. Nothing is sent off the machine.
  - **Request text:** it goes only to the local model (ticket 405). It is stored with the Intent (ticket 410) and never logged.
