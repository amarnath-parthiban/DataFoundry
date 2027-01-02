---
id: "522"
title: Measure a schema of 300 tables
labels: [wayfinder:task]
status: open
assignee:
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
