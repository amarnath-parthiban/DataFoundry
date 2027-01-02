# 26. Local app state in a SQLite file, for Schema Archaeologist

Date: 2027-01-01. Status: accepted by the maintainer on 2027-01-01, in [ticket 521](../../.wayfinder/521-df2-state-without-a-server.md). Built on 2027-01-02. Amends [ADR 0003](0003-hybrid-app-state-with-trigger-immutability.md), which keeps all app state in PostgreSQL.

## Context

The first user installs once, runs one command with no database server, and finds their Verdicts the next day ([ticket 505](../../.wayfinder/505-df2-first-user-and-workflow.md)). Today every command that keeps state needs PostgreSQL. `demo` needs none, and forgets everything when it ends.

A throwaway trial on 2027-01-01 ran Schema Archaeologist's own repositories over a SQLite file (SQLite 3.50.4, SQLAlchemy 2.1.9) on the bundled Chinook:

- A run read back equal to the one stored, a second process found the Verdict, and a new analysis kept the rejected Relationship out.
- JSONB columns needed a SQLite form. Times came back without their time zone until a column type converted them, and the stored run then no longer equalled the original.
- Triggers refused UPDATE and DELETE. `INSERT OR REPLACE` replaced a Verdict in spite of them, unless the connection had `recursive_triggers` on. Dropping a trigger was allowed.

The trial did not cover a large schema or two programs writing at once.

## Decision

- **One SQLite file holds the local app state** when `DATAFOUNDRY_DATABASE_URL` is not set. When it is set, PostgreSQL is used, as today. Nothing moves state between the two.
- **Only Schema Archaeologist works from the file.** The other four modules still need PostgreSQL and say so. In the local page they show as empty.
- **The same repositories and table definitions serve both databases**, and the same storage tests run on both.
- **Triggers refuse UPDATE, DELETE and REPLACE** on the tables ADR 0003 protects. Every connection that DataFoundry opens turns on `foreign_keys` and `recursive_triggers`.
- **A new version upgrades the file by itself**, after saving a copy beside it, and tells the person. This is an exception to rule 9 for the local file only: a PostgreSQL migration still waits for the maintainer's yes. A version that finds a file newer than it knows refuses it and changes nothing.
- **There is one file for each user**, in the operating system's application data folder, created on first use. A setting can move it. `status` prints its path, and the first run says where it is and what it holds.

## Alternatives

- **PostgreSQL started and managed by DataFoundry.** One kind of storage, but it means shipping and running a server on the person's machine. Not tried.
- **Results and Verdicts as plain files, loaded into the in-memory repositories.** No database would enforce immutability, and every command would load everything.
- **Every module on SQLite.** The first workflow uses only Schema Archaeologist. Pipeline Autopsy and ContractBreaker also use PostgreSQL's own JSON operators and `ON CONFLICT` form, and there are 27 tables in all.
- **SQLite in place of PostgreSQL.** It would rewrite the state of five working modules for no user.

## Consequences

- Each later change to Schema Archaeologist's tables is written and tested for both databases.
- Immutability in the file stops mistakes and bugs, not a determined owner, who can drop the triggers. The owner of a PostgreSQL database can do the same. The threat model must say so.
- The file holds table and column names, Verdict notes and, without `--no-values`, minimum and maximum values read from the source. The saved copies hold the same. `storage` must list them.
- A person who starts with the file and later sets up PostgreSQL starts again there.
- The PostgreSQL user who forgets to set `DATAFOUNDRY_DATABASE_URL` is no longer stopped: the command works on the local file. `status` says which of the two is in use, and the message on first use names the variable.

## Built

The code is `infrastructure/local_state.py` in Schema Archaeologist, and `state_file` in the CLI. The choices this record left open:

- **Place:** `state.db` in `%LOCALAPPDATA%\DataFoundry` on Windows, `~/Library/Application Support/DataFoundry` on macOS, and `$XDG_DATA_HOME/datafoundry` or `~/.local/share/datafoundry` on Linux. `DATAFOUNDRY_STATE_DIR` names another folder.
- **Version:** SQLite's own `user_version`, starting at 1. A change to the tables raises it and adds the statements that take a file from the version before. A test fails when the tables change and the version does not. An upgrade runs in one transaction, so a failed one leaves the file as it was and its copy is removed. No upgrade exists yet: the tests use a made-up version 2.
- **Two programs at once:** a write-ahead log, so reading never waits for a write, and a busy timeout of 30 seconds, so a write waits for another. Each use opens the file anew. A `serve` that was running during an upgrade then refuses the newer file instead of writing to it.

Measured on 2027-01-02, on Windows 10 with SQLite 3.50.4:

| What | Result |
| --- | --- |
| A run on 300 made-up tables (`scripts/wide_schema.py`: 2,685 columns, 1,200 claims) | 4.4 MB in the file, for each of 11 runs |
| Storing that run, after an analysis of 516 seconds | 0.2 s; at most 0.26 s with two processes storing five each at once |
| Reading it back and writing its report page, 3.9 MB | 0.2 s |
| `serve` answering its Overview while two `analyze` processes ran on Chinook | 190 answers, the slowest 0.13 s; both runs stored |
| Eight processes opening a file that did not exist, 20 times each, four times over | no error, and every row stored |

Nothing needed a fix for size or speed.
