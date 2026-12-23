# 05. Target architecture and integration contracts

This document separates what exists (**Verified**) from what is proposed (**Recommended**). In diagrams, dashed boxes and lines are proposed. It is the canonical source for contracts `C1` to `C8`.

## Principles

1. **One process, one machine.** Nothing in the evidence calls for more.
2. **The engines stay pure.** Domain code knows no web framework, database or model. This is existing rule 3 and is enforced.
3. **Modules meet at contracts, not at internals.** Today they meet at `api.py` files whose types are internal types. The target names a few of them, versions them and tests them.
4. **A shared package needs two users.** Existing practice, and it has kept `packages/` at 382 lines.
5. **Records are never changed.** A new fact is a new row.
6. **Add structure when a measurement asks for it.** Conditions for a worker, a service or tracing are stated in advance, in [10](10_PERFORMANCE_RELIABILITY_AND_OPERATIONS.md).

## Alternatives compared

Scores are judgements from 1 (poor) to 5 (good) for a single developer on one machine. They are not measurements.

| Criterion | Current modular monolith | **Strengthened monolith** | Plugin architecture | Separate services | Monolith with a worker |
|---|---|---|---|---|---|
| Developer complexity | 4 | 4 | 2 | 1 | 3 |
| Operational complexity | 5 | 5 | 4 | 1 | 3 |
| Performance | 4 | 4 | 4 | 2 | 4 |
| Testability | 4 | 5 | 3 | 2 | 3 |
| Deployment | 5 | 5 | 4 | 1 | 3 |
| Reliability | 3 | 4 | 3 | 2 | 4 |
| Extensibility | 3 | 4 | 5 | 4 | 3 |
| Resource use | 5 | 5 | 5 | 2 | 4 |
| Portfolio value | 3 | 5 | 3 | 3 | 3 |

**Recommendation: strengthen the monolith.** It adds three things to what exists: versioned contracts between modules, an execution summary that all modules can answer, and a claim tier for "undecided".

- **Plugins** would pay off only with outside contributors. There are none, and a plugin API is a promise that is expensive to keep.
- **Services** would add networking, deployment and partial failure to a tool that one person runs locally.
- **A worker** would help only with long jobs started from the page. The page starts none today.

## System context

```mermaid
flowchart TB
  P["Person: engineer or reviewer"]
  subgraph L["One machine"]
    DF["DataFoundry CLI and local page"]
    PG[("App state, PostgreSQL")]
    OL["Ollama, optional"]
    SVC["Service under test, loopback only"]
    FS["Reports, exports, logs"]
  end
  SRC[("Sources: PostgreSQL, MySQL, SQLite, DuckDB, files")]
  EV["OpenLineage event files"]
  GH["GitHub Pages: published reports"]
  P --> DF
  DF -->|"read only"| SRC
  DF --> PG
  DF -->|"checked answers only"| OL
  DF -->|"safe methods, budgets"| SVC
  EV --> DF
  DF --> FS
  FS -->|"on release"| GH
```

## Components

```mermaid
flowchart TB
  subgraph Apps
    CLI["apps/cli"]
    API["apps/api"]
    WEB["apps/web"]
  end
  subgraph Modules
    SA["Schema Archaeologist"]
    DM["Data Mirage"]
    PA["Pipeline Autopsy"]
    CB["ContractBreaker"]
    IC["Intent Compiler"]
  end
  subgraph Packages
    AI["ai"]
    RK["report_kit"]
    AC["source_access"]
    CT["contracts, proposed"]
  end
  WEB -->|"HTTP on 127.0.0.1"| API
  CLI --> SA & DM & PA & CB & IC
  API --> SA & DM & PA & IC
  API -.->|"proposed, S1.5"| CB
  DM & PA & IC --> SA
  SA & PA & IC --> AI
  SA & DM & PA & CB & IC --> RK
  SA & DM & IC --> AC
  DM & IC -.-> CT
  SA -.-> CT
  classDef proposed stroke-dasharray: 5 5
  class CT proposed
```

## Module dependency boundaries

```mermaid
flowchart LR
  A["apps"] --> M["module api files"]
  M --> AP["application"]
  AP --> D["domain"]
  I["infrastructure"] --> AP
  I --> D
  M --> I
  M --> PK["packages"]
  PK -. "never" .-x M
  D -. "never" .-x I
```

Rules in force today (Verified, 20 import contracts):

| From | May use | May not use |
|---|---|---|
| `apps/*` | A module's `api` | Any other part of a module |
| Data Mirage, Pipeline Autopsy, Intent Compiler | Schema Archaeologist's `api` | Each other |
| ContractBreaker | Shared packages | Any module |
| Domain and application layers | Standard library, Pydantic, numeric libraries | FastAPI, SQLAlchemy, DuckDB, Typer |
| `packages/*` | Each other, sparingly | Any module |

**Proposed additions:** a contract that `packages/contracts` imports only Pydantic, and a rule that cross-module data uses a type from it. Everything else stays.

### The contracts package

**Recommended:** `packages/contracts`, holding only frozen Pydantic models and their JSON Schema. It meets the two-user rule as soon as Data Mirage and Intent Compiler both read `SchemaGraph`. It must hold no logic, no storage and no defaults that change meaning. Move a type into it when a second module needs it, not before. `C1` comes first; `C2` to `C8` stay where they are defined today until then.

## Vocabulary

`GLOSSARY.md` stays canonical. Proposed additions, each to be added in the change that builds it: **Undecided claim**, **Schema graph**, **Search coverage**, **Journal**, **Execution summary**, **Pass-bar decision**. `GLOSSARY.md` lists Narration twice and lists the model call both as "Model invocation" and as "ModelInvocation" (Verified); merge them when it is next edited.

## Execution model

Each module has its own run entity: AnalysisRun, WorkflowRun and Investigation, ContractRun, PlanRun, and the dataset record. They differ for good reasons and should stay apart. **A single universal execution table was considered and rejected**: it would need a migration of append-only data, and most of its columns would be empty.

What is missing is a common way to list and link them. Hence `C6`, a read model that each module computes from its own tables.

```mermaid
stateDiagram-v2
  [*] --> requested
  requested --> refused: validation or missing Approval
  requested --> running
  running --> completed
  running --> completed_with_gaps: something was capped or skipped
  running --> failed
  running --> interrupted: process ended
  completed --> [*]
  completed_with_gaps --> [*]
  failed --> [*]
  refused --> [*]
  interrupted --> [*]
```

`completed_with_gaps` and `interrupted` are proposed. The first makes F-11 and F-27 visible. The second is derived when a run has a start and no end; nothing is written after the fact.

## Event model

Today every CLI invocation writes a JSONL log with a trace identifier and names from a fixed catalogue ([ticket 013](../../.wayfinder/013-events-and-execution-ids.md)). Intent Compiler also emits OpenLineage events that Pipeline Autopsy reads. **Keep both.** Add no event bus: there is one process, and nothing subscribes.

Proposed new events: `search_capped`, `probe_failed`, `violation_dropped`, each with counts and an error class and never with a value.

## Artifact model

```mermaid
flowchart LR
  R["Run record, append-only"] --> E["Evidence, versioned JSON"]
  E --> J["JSON report"]
  J --> H["Offline HTML page"]
  E --> P["Local page"]
  E --> V["Verdict or Approval, append-only"]
  V --> N["Later runs read it"]
  H -->|"release only"| S["Published site"]
```

An artifact is always rebuilt from stored Evidence and never edited. Every report should carry five facts: contract name and version, code version and commit, trace identifier, configuration with seed, and whether the evidence is real, simulated or development. The first four partly exist; the commit and the last do not (F-10, F-07).

## Integration contracts

General rules, **Recommended**:

- **Versioning.** An integer `schema_version`, as every stored document already has (Verified). Adding an optional field keeps the number. Removing, renaming or changing the meaning of a field raises it.
- **Compatibility.** A reader accepts its own version and the one before. It ignores unknown fields and refuses unknown versions with a clear message.
- **Validation.** A producer validates on writing, a consumer on reading. One test per contract reads a stored example of every version ever released.
- **Persistence.** Contracts are stored by their owner only. Consumers keep an identifier, never a copy.

| ID | Contract | Owner | Consumers | State |
|---|---|---|---|---|
| C1 | `SchemaGraph` | Schema Archaeologist | Data Mirage, Intent Compiler, page, exports | Proposed; the data exists as claims |
| C2 | `SyntheticDatasetManifest` | Data Mirage | Page, Pipeline Autopsy simulator, scorecard | Exists as `dataset.json`, version 1 |
| C3 | `InvestigationResult` | Pipeline Autopsy | Page, incidents, scorecard | Exists as `investigation.json`, version 1; needs baseline and coverage |
| C4 | `ViolationJournal` | ContractBreaker | Replay, page, report | Proposed |
| C5 | `PlanManifest` | Intent Compiler | Approval, page, Pipeline Autopsy through events | Exists, version 1; needs join provenance |
| C6 | `ExecutionSummary` | Each module, one shape | Page, `run list` | Proposed read model |
| C7 | `EvaluationResult` | Each module's evaluation | Scorecard, CI summary, site | Proposed; five different shapes today |
| C8 | `ReviewDecision` | The module that owns the claim | Later runs, page | Exists three times (claims, Suspects, Violations) |

### C1. SchemaGraph, version 1

**Purpose.** One reviewed description of how a source's tables join, for use outside Schema Archaeologist.

| Field | Required | Meaning |
|---|---|---|
| `schema_version` | Yes | 1 |
| `source_id`, `snapshot_id`, `run_id` | Yes | Where it came from |
| `code_version`, `code_commit` | Yes | See S0.2 |
| `assets[]` | Yes | Name, Role if labelled, row count if known |
| `keys[]` | Yes | Asset, columns, `origin`, `tier`, `decision`, confidence |
| `relationships[]` | Yes | Child and parent asset and columns, `origin`, `tier`, `decision`, confidence |
| `coverage` | Yes | Counts checked, capped and failed |
| `claim_id` on each item | Yes | Link to its Evidence |
| `cardinality`, `ordered_pairs` | No | One-to-one or many; date pairs that hold in the source |

- `origin`: `declared`, `inferred` or `both`. `tier`: `selected` or `undecided`. `decision`: `accepted`, `rejected` or `none`.
- **Rule for consumers.** Use an item when it is accepted, or declared, or selected and not rejected. Never use an undecided item without an accept. State in the output which kind was used.
- **Persistence.** Computed from claims and Verdicts at the time of reading. Consumers record `run_id` and the time, so the same graph can be computed again from append-only data.
- **Validation test.** For each benchmark, the graph holds exactly the selected claims of the run, and an undecided item is refused by both consumers.

### C2. SyntheticDatasetManifest, version 1 and next

Keep version 1. Add as optional: `intended_uses` and `limits` (from the five objectives in [04](04_MODULE_CAPABILITY_REVIEW.md)), `ordered_pairs` with the source's rate and the copy's, `graph_run_id`, `code_commit`, `baseline_measured` (false when a person skips it). Required today and kept: configuration, seed, generator, fidelity, risk, lineage.

### C3. InvestigationResult, next

Add as optional: `baseline` (run identifiers, the policy, exclusions with reasons), `coverage` (classes that could not be judged, today's `blind_detectors`), `evidence_kind` (`simulated`, `recorded` or `live`).

### C4. ViolationJournal, version 1

| Field | Required | Meaning |
|---|---|---|
| `contract_run_id`, `engine_version`, `seed` | Yes | Identity |
| `requests[]` | Yes | Position, operation, method, path, headers with credentials removed, body, status, response hash, parent position |
| `failures[]` | Yes | Position, check, operation, outcome class |
| `shortest[]` | No | Positions of the shortest history found |
| `clean_start` | Yes | `new_process`, `reset_command` or `none` |
| `truncated` | Yes | True when a size limit was reached |

**Persistence.** Append-only, owned by ContractBreaker. **Sensitive data.** Request bodies are generated by the tool, but a specification's examples can hold real values; the threat model must say so (T-07 in [09](09_SECURITY_PRIVACY_AND_GOVERNANCE.md)).

### C5. PlanManifest, next

Add as optional: for each join, `graph_claim_id` or `not_in_graph`; `reading`, a plain description made by code from the Intent. Both are part of what the person approves. **The hash must cover them**, or an Approval would not bind to what was shown.

### C6. ExecutionSummary, version 1

`id`, `module`, `kind`, `started_at`, `ended_at`, `status` (from the state diagram), `subject` (source, service or workflow), `code_version`, `code_commit`, `trace_id`, `gaps[]`, `links[]`, `headline` (one line). Each module answers `list_executions(limit, before)`. This also gives the API paging (F-24).

### C7. EvaluationResult, version 1

For each measure: name, value, count and total or a list of per-case results, interval and method, bar, `decision` (`met`, `missed` or `undecided`), dataset version, `split` (`development` or `holdout`), `evidence_kind`, seeds, code and model versions. Existing files stay as published. New evaluations write this next to their own detail. The decision rule is in [08](08_EVALUATION_TESTING_AND_QUALITY.md).

### C8. ReviewDecision

Three stores exist with the same idea: accept or reject, by whom, when, on what. Keep the tables apart, since their subjects differ. Share the shape: `subject_kind`, `subject_id`, `decision`, `decided_by`, `decided_at`, `note`, `trace_id`. The latest decision wins, as now.

## Execution lifecycle

```mermaid
sequenceDiagram
  actor U as Person
  participant C as CLI or page
  participant M as Module
  participant S as Source
  participant D as App state
  U->>C: start with configuration
  C->>M: trace id, configuration, code commit
  M->>S: read only
  S-->>M: structure and data
  M->>M: compute, count caps and failures
  M->>D: one transaction: record, Evidence, gaps
  M-->>C: result and identifier
  C-->>U: headline, gaps, link to detail
```

A single transaction at the end is how `analyze` works today (Verified). It means a crash leaves no half-written run, and also that a failed run may leave no record at all. Recommended: write the start first, then the result, so that `interrupted` can be derived.

## Evidence and artifact lifecycle

```mermaid
flowchart TB
  O["Observation in the source"] --> F["Feature or measure"]
  F --> CL["Claim with confidence and tier"]
  CL --> EV["Evidence stored with the claim"]
  EV --> SH["Shown to a person"]
  SH --> DE["Decision"]
  DE --> GR["SchemaGraph"]
  GR --> US["Used by Data Mirage or Intent Compiler"]
  US --> TR["Output names the claims it used"]
  EV -.->|"retention policy, MD-10"| RT["Values redacted, claim kept"]
```

## Cross-module workflow

```mermaid
flowchart LR
  subgraph SA["Schema Archaeologist"]
    G["SchemaGraph C1"]
  end
  subgraph DM["Data Mirage"]
    M["Manifest C2"]
  end
  subgraph IC["Intent Compiler"]
    PL["PlanManifest C5"]
    PR["PlanRun, OpenLineage events"]
  end
  subgraph PA["Pipeline Autopsy"]
    IN["InvestigationResult C3"]
  end
  G --> M
  G -.->|"S1.3 and S3.1"| PL
  M --> PL
  PL --> PR
  PR --> IN
```

ContractBreaker is absent on purpose. It joins at `C6`, `C7` and `C8` only.

## Data flow

```mermaid
flowchart LR
  SRC[("Source")] -->|"whole tables, read only"| TMP[("Temporary DuckDB file")]
  TMP --> PRO["Profiles: counts, min, max"]
  TMP --> CLM["Claims and up to 10 sample values for a Finding"]
  PRO --> APP[("App state")]
  CLM --> APP
  TMP -->|"Data Mirage"| GEN["Generated rows"]
  GEN --> OUT["New SQLite, Parquet or PostgreSQL"]
  APP --> REP["Reports"]
  TMP -->|"deleted at the end"| X["Gone"]
```

Real values leave the source at three points: the temporary copy, minimum and maximum, and sample values. [09](09_SECURITY_PRIVACY_AND_GOVERNANCE.md) covers each.

## AI boundaries

```mermaid
flowchart LR
  EV["Evidence or catalog"] --> PR["Versioned prompt"]
  PR --> MO["Local model, pinned by digest"]
  MO --> TX["Untrusted text"]
  TX --> VA{"Schema and rule checks"}
  VA -->|"fails"| RE["Discarded, reason recorded"]
  VA -->|"passes"| DR["Draft: an explanation or an Intent"]
  DR --> HU["Shown to a person, or validated and approved"]
  HU --> EN["Deterministic engine"]
  MO -. "never" .-x EN
```

## Security boundaries

```mermaid
flowchart TB
  subgraph U["Untrusted"]
    A1["Source contents and names"]
    A2["Event files and specifications"]
    A3["Model output"]
    A4["Other web pages in the browser"]
  end
  subgraph T["Trusted: the user's account"]
    B1["CLI"]
    B2["API on 127.0.0.1"]
    B3[("App state")]
  end
  subgraph R["Restricted: runs on untrusted input"]
    C1["DuckDB with limits"]
    C2["Schemathesis subprocess"]
  end
  A1 -->|"read-only session, typed values"| C1
  A2 -->|"size limits, schemas"| B1
  A3 -->|"checks"| B1
  A4 -->|"host, origin and token checks"| B2
  B1 --> B3
  B1 --> C1
  B1 -->|"minimal environment, proposed"| C2
```

## Storage

| Store | Holds | Decision |
|---|---|---|
| PostgreSQL | Records and Evidence | Keep. It gives triggers, transactions and JSONB. An in-memory store serves the first run |
| DuckDB files | Temporary analysis | Keep. Report and clear leftovers after a crash (S5.3) |
| File system | Reports, exports, logs, benchmark cache | Keep. Add a size report and a clear command |
| SQLite as a second app state | Would remove the server requirement for new users | **Deferred.** It would double the storage tests, and immutability relies on PostgreSQL triggers. The in-memory first run answers most of the need. Reopen if setup is shown to stop people |

## API and CLI

**API.** Keep it on 127.0.0.1, without accounts, with its present checks. Add: ContractBreaker's lists and details (S1.5), `C6` for all modules with paging, one endpoint for a claim's Evidence, and Verdicts on Suspects and Violations through the existing write path. Do not add an endpoint that starts a run until the page needs it and the worker condition below is met. Generate the page's types from the API's schema so that a field like Evidence cannot go missing unnoticed.

**CLI.** Commands grew by module: Schema Archaeologist's are at the top level (`analyze`, `report`) and the others in groups. Keep every existing name. Add three: `datafoundry demo` (S5.1), `status` (executions through `C6`) and `storage` (S5.3). Split `main.py` by group when it is next changed for another reason; it is not worth a change of its own.

## Background work

**Decision (Recommended): no worker now.** Long jobs run in the foreground of the CLI, which shows progress and can be stopped. Build one only when all three hold: a person must start a job from the page; that job's median time is over 30 seconds; and closing the page must not stop it. The first version would be a subprocess with a row in the database, not a queue.

## Migration strategy

1. **Add, then use, then stop using.** New fields are optional; old readers keep working.
2. **Never rewrite a stored record.** Old runs simply lack the new fields, and readers say "not recorded".
3. **One contract at a time,** C1 first, each with a test on an example of the old version.
4. **Migrations are written and tested in a scratch database,** and applied to the maintainer's only on request (rule 9, MD-08). `0010` and `0011` should be applied or consciously deferred before any new one is written.
5. **Rollback.** Each step is one pull request that can be reverted. An added empty column or table is harmless if its code is reverted.

## Acceptance criteria for this architecture

- Twenty existing import contracts, plus the one for `packages/contracts`, hold.
- Data Mirage and Intent Compiler read joins only through `C1`.
- A test loads a stored example of each released contract version.
- The page can list the executions of all five modules through one shape.
- No new service, queue or tracing dependency was added without its stated condition.
