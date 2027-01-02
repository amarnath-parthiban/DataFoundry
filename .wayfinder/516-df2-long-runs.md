---
id: "516"
title: Do long runs need a worker
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "500"
blocked_by: ["507", "522"]
---

## Question

Is background execution needed for one person on one machine?

- Measured: TPC-H SF10 takes 17.9 minutes and 5.2 GB in one process. Nobody has measured a schema of several hundred tables, where the number of candidates grows, not the rows.
- The target is 300 tables and about 90 million rows on a laptop with 16 GB ([ticket 505](505-df2-first-user-and-workflow.md)).
- Options: keep one process with progress and a safe stop; let a failed or stopped run continue from a checkpoint; or add `apps/worker` with a queue in PostgreSQL.
- A worker meets the condition ticket 013 set for OpenTelemetry, so that question comes with it.
- Today a failed run stores no results, and everything is written in one transaction at the end.
- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md) plans no hours for a worker, so a yes has to displace something.
- The first user has no PostgreSQL ([Keeping state without a server](521-df2-state-without-a-server.md)), so a queue there would not serve them. A worker or a checkpoint has to work from the local file.
- Measured in [Measure a schema of 300 tables](522-df2-measure-a-wide-schema.md): 300 ordinary made-up tables take 7.1 minutes and 2.4 GB in one process. The worst case fails on memory while candidates are made, which a worker would not fix. What a person lacks is progress during the probing, and a way to keep a stopped run's work.

Needs the maintainer's decision: a worker yes or no. Measure a wide schema before choosing one.

## Waits for

- [What fits in Phases 0 to 2](507-df2-scope-and-budget.md)
- [Measure a schema of 300 tables](522-df2-measure-a-wide-schema.md)

## Resolution

Decided by the maintainer on 2027-01-02, who took the recommendation made for this ticket as it stood.

- **No worker.** One process, which shows its progress and can be stopped safely: the temporary copy is deleted and no partial run is stored.
- **No checkpoint.** A stopped run starts again from the beginning.

The measurements in [Measure a schema of 300 tables](522-df2-measure-a-wide-schema.md) support this: an ordinary source takes minutes in one process, and a worker would not have fixed the memory of the worst one. OpenTelemetry stays not planned.
