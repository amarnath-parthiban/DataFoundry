# 10. Performance, reliability and operations

Measured values are the project's own, from one workstation, and were not repeated here. Targets are **provisional**. Statements about today are Documented in the project's reports, or Verified in code where a finding is named; proposals are Recommended.

## Assessment

Performance is good enough for the product's purpose, and it is measured. The two real limits are Data Mirage's memory and ContractBreaker's benchmark time. Reliability is sound against wrong answers and weaker at explaining partial ones.

| Operation | Measured | Source |
|---|---|---|
| Analyze TPC-H SF1, 8.7 million rows, SQLite | 144 s | [EVALUATION_STRATEGY.md](../EVALUATION_STRATEGY.md) |
| Analyze SF1, PostgreSQL | 218 s | Same |
| Analyze SF10, SQLite | Within 30 minutes and 8 GB | [Ticket 020](../../.wayfinder/020-sa-larger-databases.md), pull request #221 |
| Analyze SF10, PostgreSQL | 17.9 minutes, peak 5.2 GB (measured on 2026-12-24, after this audit) | [EVALUATION_STRATEGY.md](../EVALUATION_STRATEGY.md) |
| Generate SF1 | 1,500 s, peak 8,329 MB | `reports/mirage/latency/` |
| ContractBreaker development benchmark | 500 s, 8 workers; bar 120 s | `reports/contract/v0.1.0/` |
| Two small analyses, one generation and eight ingests, in memory | Ready in well under a minute | Observed in this audit, not timed |
| Default test suite | 311 s | This audit |

## Workload classes

| Class | Example | Time budget | Memory budget | Interaction |
|---|---|---|---|---|
| **W1 Small, interactive** | Chinook, Northwind; a page request | Analysis under 10 s; page data under 0.5 s | 1 GB | Wait |
| **W2 Medium** | AdventureWorks, SF0.1 | Under 2 minutes | 4 GB | Progress shown |
| **W3 Large analytical** | SF1: analyze, generate | 4 minutes to analyze; 25 to generate, today's level | 8 GB | Progress, cancel |
| **W4 Long-running** | SF10; weekly evaluations | 30 minutes | 8 GB | Background shell; result can be found later |
| **W5 Constrained** | A laptop with 8 GB; no Ollama, no PostgreSQL | W1 and W2 must work | 2 GB for DataFoundry | State limits before starting |

W5 matters most for the portfolio: a reviewer's laptop is the machine that counts. It has never been measured.

## Resource management

- **DuckDB** is limited to 4 GB for analysis and spills to disk. Derive the limit from the machine, at most half of its memory, and record it with the run.
- **Data Mirage** should estimate its memory from rows and columns before it starts (about 1 KB a row today) and refuse, with the number, above a limit that can be raised. `--max-rows` is a rough form of this.
- **Disk.** Check free space before copying a source. A full disk in the middle of an analysis is a poor way to learn about it.
- **One heavy job at a time.** Two analyses at once can exceed memory. A lock file in `~/.datafoundry` with a clear message is enough.

## Memory in Data Mirage

Tables are lists of Python values. In order of value for effort:

1. **Do not always make the baseline.** Generating and measuring it takes 543 of 1,500 s. It is needed for evaluation and seldom by a person who wants a copy. Make it optional, and record that it was skipped (`C2`). **This is the cheapest gain in the project:** about a third of the time, for a flag.
2. **Hold columns as NumPy or Arrow arrays** instead of lists. Expected to cut memory several times over for numbers (Inferred). NumPy is already used.
3. **Write each table when it is finished** and keep only its keys, plus the columns that children need.
4. Streaming generation is not justified yet.

Steps 2 and 3 change the core generator. Do them only after S3.4 has settled how links are made, or the work is done twice.

## Query performance

- The page's list endpoints read every snapshot and all claims of every run to count them (F-24). Count in SQL and page, as part of `C6`. With tens of runs this is harmless; with thousands it is not.
- Pipeline Autopsy loads each earlier run's events by a separate query. A window of 30 runs (S4.2) limits that without other work.
- Every table is copied with `SELECT *`. Copying only the columns that candidates and Findings need would save time on wide tables. Measure how much on AdventureWorks before building it.

## Lifecycle, progress and cancellation

| Need | Now | Proposed |
|---|---|---|
| Progress | Log lines for each step | One line: phase, table n of m, time |
| Cancel | Ctrl+C; the temporary folder is removed on a normal exit | The same, tested on Windows and Linux; message says nothing was saved |
| Interrupted run | No record | Start is recorded, so `interrupted` can be shown |
| Time limit | Intent runs and ContractBreaker have one | Optional for `analyze` and `generate` |
| Resume | None | **Not proposed.** Runs are short enough to repeat |

## Failure handling

| Failure | Today | Target |
|---|---|---|
| Source goes away | Run fails with its class | Same, and the start is on record |
| One column pair cannot be compared | Error class kept for containment; silent for three other checks (F-11) | Counted for all, shown as coverage |
| A search limit is reached | Silent (F-11) | Counted and shown |
| Source changes while it is read | Not detected (F-12) | PostgreSQL: one repeatable-read transaction for all tables. Others: compare row counts before and after and say so |
| Ollama is missing or slow | Feature is skipped; the result stands | Keep |
| App database is missing | Command fails | Clear message naming the in-memory alternative |
| Disk full | Not examined | Check first; clean up after |
| A result file exists | Refused | Keep |

The rule: **a run is `completed` only if everything it set out to check was checked. Otherwise it is `completed_with_gaps`.**

For F-12, DuckDB reads PostgreSQL through its own extension; whether one snapshot can cover all copies on one connection is **Uncertain** and is the first thing to test. If it cannot, detection by counts is the fallback.

## Recovery

- **State** is one PostgreSQL database. Document `pg_dump` and a restore, and test the restore once per release. No tool is needed.
- **Temporary data** is found and offered for removal on the next start (T-06).
- **Artifacts** can be rebuilt from stored Evidence. `report` and `dataset report` do this already.
- **Benchmarks** can be fetched again, by hash.

## Storage growth

| What | Size seen | Growth | Action |
|---|---|---|---|
| Benchmark cache | 15 GB, of it 11.7 GB for SF10 | By use | `storage` lists it; `storage clear benchmarks` removes it after a question |
| Logs | 3.2 MB in 94 files | One file per command, for ever | List; remove by age on request |
| Reports in the repository | 12 MB | With each release | Keep; large evidence could go to release assets once it passes about 50 MB |
| App state | Not measured | One set of rows per run | Show size per module |
| Left-over demo folders | A few | By crash | List |

Never delete anything without a request. The command shows sizes first.

## Observability

JSONL logs with a trace identifier are the right level for one person's tool. Add durations for each phase to the stored run, as Data Mirage does, so that a slow run can be explained afterwards. Add `status`, which prints the last executions, their gaps and what is configured.

### Conditions for more machinery

| Addition | Build it when | Now |
|---|---|---|
| **A worker** | A person must start a job from the page, its median time is over 30 s, and closing the page must not stop it | No |
| **OpenTelemetry** (issue #86) | Two processes take part in one operation, or a question about time could not be answered from the logs twice | No |
| **A queue or broker** | Several workers on more than one machine | No, and not foreseen |
| **A cache service** | A measured page request misses its budget after the counts are fixed | No |

Log fields already follow OpenTelemetry's names (Documented), so waiting costs nothing.

## Benchmark method

1. Name the machine, system, versions and commit.
2. Fix data by hash and configuration by file.
3. Run three times after one warm-up for W1 and W2, and once for W3 and W4. Report the median and range, or say "one run".
4. Record peak memory of the process and the size of the temporary folder.
5. Give the time of each phase.
6. Compare on the same machine on the same day. Never compare with a number from another machine.
7. A performance change shows its result before and after, and the unchanged output: the same Keys and Relationships at SF1.

CI machines vary too much for a time limit that blocks. Use them for output checks, and one named machine for time at each release.

## Acceptance criteria

1. W1 and W2 pass on a machine limited to 8 GB, measured and published once.
2. `generate` without a baseline takes at least 30% less time at SF1, with identical rows for the same seed.
3. Every cap and probe failure is counted on its run, tested with a lowered cap.
4. A run ended by force leaves a visible start and no hidden temporary folder.
5. PostgreSQL at SF10 is measured, or issue #42 says that it will not be. **Met on 2026-12-24.**
6. Page requests on 200 stored runs answer within 0.5 s.
7. A restore from a dump has been done once and written down.
