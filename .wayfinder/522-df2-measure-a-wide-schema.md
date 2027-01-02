---
id: "522"
title: Measure a schema of 300 tables
labels: [wayfinder:task]
status: closed
assignee: Amarnath Parthiban
parent: "500"
blocked_by: []
---

## Question

What happens when `analyze` reads a source with 300 tables or more?

The target is 300 tables and about 90 million rows on a laptop with 16 GB ([ticket 505](505-df2-first-user-and-workflow.md)). The largest benchmark has about 70 tables. The number of candidate Relationships grows with the tables, and nobody has measured that.

- Build the wide source locally with a script, so that nothing is downloaded. A schema from [Larger and badly named schemas to evaluate on](503-df2-larger-schemas.md) is closer to a real one, and each download needs the maintainer's yes.
- Record the time and the peak memory of each step, the number of candidates, the size of the stored results, and the size of the report.
- The size of the results matters twice: they must also fit a local SQLite file ([Keeping state without a server](521-df2-state-without-a-server.md)).
- Say what breaks first, and whether one process is enough. Do not fix it here: [What fits in Phases 0 to 2](507-df2-scope-and-budget.md) holds 18 hours for the measurement and the fixes.

A made-up schema shows time and memory only. It says nothing about accuracy.

## Resolution (2027-01-01)

`scripts/wide_schema.py` builds the source from a fixed seed and measures one `analyze`. The results are in [reports/archaeologist/latency/2027-01-01](../reports/archaeologist/latency/2027-01-01/). Nothing was downloaded. The machine has 32 GB of memory and an 8-core Ryzen 7 5700X3D; state was kept in memory.

| Source | Tables | Rows | Candidates made | Candidates probed | Probing, minutes | `analyze`, minutes | Peak memory |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Ordinary | 80 | 0.3 million | 72,640 | 38,012 | 0.5 | 0.7 | 0.6 GB |
| Ordinary | 160 | 0.7 million | 269,027 | 135,271 | 1.9 | 2.4 | 1.1 GB |
| Ordinary | 300 | 1.2 million | 935,257 | 428,279 | 5.8 | 7.1 | 2.4 GB |
| Ordinary, ten times the rows | 300 | 12.4 million | 738,521 | 398,547 | 7.8 | 9.8 | 2.6 GB |
| Every column filled | 40 | 0.2 million | 433,206 | 152,678 | 0.8 | 1.1 | 0.8 GB |
| Every column filled | 300 | 1.2 million | Not reached | Not reached | Not finished | Stopped at 2.8 | 10.1 GB |

- **300 ordinary tables fit one process:** 7.1 minutes and 2.4 GB, with 1.2 million rows.
- **Ten times the rows cost little more:** 12.4 million rows took 9.8 minutes and 2.6 GB. The number of tables decides the time here, not the rows. 90 million rows over 300 tables was not measured.
- **What breaks first is memory, not time.** With every column filled, 300 tables passed the 10 GB limit while candidates were still being made. Many sets of columns are then unique by accident, and each becomes a composite Key that every other table is paired with. At the rate of the 40-table run, 300 tables would make about 24 million candidates, and `candidates.relationship_candidates` builds the whole list before `prune` sees it. That this list filled the memory is worked out from those figures, not seen in a memory profile.
- **Time follows the number of candidates probed,** at 0.8 to 1.2 ms each in the ordinary sources, and that number grows with the square of the tables. Probing takes 81% of the run at 300 ordinary tables.
- **Integer IDs that all start at 1 defeat the probe.** 371,385 of 428,279 probed candidates held, because small numbers are contained in larger ranges of numbers. Each was then scored.
- **Results stay small:** 2.3 MB as JSON and a 3.9 MB report for 300 tables. A run of 40 tables took 1.9 times its JSON size in a SQLite file, so 300 tables would need about 4.4 MB a run. That last figure is worked out, not measured.

**One process is enough for an ordinary source of this size. The filled case is not handled.** The fixes to try first, for the 18 hours ticket 507 holds:

1. Prune each candidate as it is made, so the full list is never in memory.
2. Skip single-column candidates that only the range of small integers supports, or probe them last.
3. Say how far the run is while it probes. Today nothing is shown between the phases, for minutes.

**How far to trust this.** The source is made up. The ordinary one makes 10 to 11 candidates for each pair of tables at 80 to 300 tables. Stored runs of public databases make 6 (Pagila), 9 to 14 (Chinook) and 41 (TPC-H). The filled one makes 271 at 40 tables, far above all of them, so treat it as a worst case. No real schema of this size was measured, and neither were 300 tables with 90 million rows, PostgreSQL as the source, or a laptop with 16 GB.
