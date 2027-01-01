---
id: "505"
title: The first user and the first workflow
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "500"
blocked_by: []
---

## Question

Who exactly is DataFoundry 2.0 for first, and what must they be able to finish?

- The person: a data engineer who inherited an undocumented database, a consultant doing a migration, or an analyst without access to the original team. Pick one.
- The moment: what they have on day one (read-only credentials, a dump, a file) and what they are allowed to run.
- The result they take away: a map, a documentation page, a DDL or diagram export, a list of doubts to ask colleagues about.
- How we would know it worked: a time, and a question they could not answer before.
- Which of the proposal's workflow A steps are needed for that result, and which are not.

Needs the maintainer's decision: all of it. The recommended start is the proposal's workflow A for a data engineer, on a source they may read but not change.

## What exists now (checked at `2212c79`)

- `datafoundry demo` needs no setup, but analyzing a database of your own needs a PostgreSQL app database.
- `analyze` copies each table it examines, whole, into a temporary DuckDB file on the user's machine. `--no-values` changes what is stored, not what is read. No option leaves out a table, a column or a schema.
- The documentation asks for a non-production copy, and no module opens a source marked production.
- The largest benchmark has about 70 tables. The largest volume measured is about 87 million rows, in 17.9 minutes.
- The report covers one run: the graph, Findings, claims and undecided claims. Nothing describes the database table by table for a colleague.

## Resolution

Decided by the maintainer on 2027-01-01.

- **The person and the job:** a data engineer who inherited an undocumented database and must keep it running and change it safely. Mapping it to a new system is out of Phase 2.
- **The source:** a restored backup, a replica or a test copy. Live production stays out. This is reopened if most people in [Talk to three to five data engineers](506-df2-user-conversations.md) had only production.
- **Rows on their machine:** the temporary copy stays. The person is told before it starts, and can leave out tables and columns they may not copy.
- **Setup:** one install and one command, with no server, and their Verdicts still there the next day. How that state is stored is [Keeping state without a server](521-df2-state-without-a-server.md).
- **Size:** up to 300 tables and about 90 million rows, on a laptop with 16 GB of memory. The row count is measured; 300 tables is a judgement.
- **What they take away:** a document they can send, as one offline HTML file. It gives each table's likely purpose, its Keys and joins, how sure DataFoundry is of each, and a list of open questions for colleagues. The map is for finding the way during review. The DDL, DBML and Mermaid exports stay as they are.
- **How we know it worked:** one person, on their own database, without help:
  1. gets from install to the first document in under 30 minutes of their own time, not counting the analysis (a first guess);
  2. answers a question they wrote down beforehand and could not answer;
  3. finds no wrong join that was presented as certain. Wrong joins marked as doubtful are counted and do not fail the test.

  This is a test with a person, apart from the benchmark pass bars.

**The proposal's workflow A, step by step.** [What fits in Phases 0 to 2](507-df2-scope-and-budget.md) sets the hours and may cut further.

| Step | Decision |
| --- | --- |
| 1. Discover available databases | Out: the person names the one they inherited |
| 2. Extract schemas | In, exists |
| 3. Profile datasets | In, exists; leaving out tables and columns is new |
| 4. Infer Keys and Relationships | In, exists |
| 5. Identify business entities | In |
| 6. Identify sensitive fields | In, from names only at first, to suggest what to leave out before anything is copied |
| 7. Discover pipeline metadata | Out |
| 8. Lineage and dependency graph | View definitions only; amended by ticket 507: first on the stretch list |
| 9. Generate documentation | In: the main result |
| 10. Point out uncertain Relationships | In, exists; becomes the open questions |

Links between two databases and new connectors are not needed for this workflow.
