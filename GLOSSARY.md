# DataFoundry

The shared language of DataFoundry: discovering, profiling and reasoning about data sources. These terms are used across modules; module-specific terms are added when a module first needs them.

## Language

**Workspace**:
The boundary that owns data sources and everything derived from them. There is one default workspace for now.
_Avoid_: Project, tenant, environment

**DataSource**:
A system that holds data and can be connected to, such as a database. It can be marked production, and then no module connects to it; what is already stored about it stays readable.
_Avoid_: Connection, database (when meaning the registered source)

**DataAsset**:
A data object inside a data source, such as a table or view.
_Avoid_: Table (when meaning the general concept), object, dataset

A data asset's identity is its qualified name: the same name across snapshots is the same asset, and a renamed asset is a new one.

**Column**:
A named attribute of a data asset as recorded in one schema snapshot. It exists only within that snapshot.
_Avoid_: Field, attribute

**SchemaSnapshot**:
The immutable structure of a whole data source at one point in time. A structural change produces a new snapshot; it never edits an old one.
_Avoid_: Schema version, table snapshot

**AnalysisRun**:
One traceable execution of analysis against exactly one schema snapshot, under a recorded algorithm version and configuration. Re-analysing the same snapshot produces a new run.
_Avoid_: Job, scan, execution

**Code commit**:
The Git commit of the DataFoundry code that made a stored run, SyntheticDataset or evaluation, marked `-dirty` when that code had uncommitted changes. It is "not recorded" outside a checkout, and for anything stored before it was kept.
_Avoid_: Version (the module's release number), revision

**ColumnProfile**:
The statistics and inferred properties of one column, as produced by an analysis run.
_Avoid_: Column stats

**Key**:
One or more columns that uniquely identify the rows of a data asset. Its origin is either declared or inferred (with a confidence).
_Avoid_: Candidate key, unique column combination, UCC

**Relationship**:
A link between columns of data assets. Its origin is either declared (stated in the source's schema) or inferred (proposed by an analysis run with a confidence).
_Avoid_: Join, link, foreign key (when origin is unknown)

**Finding**:
Something suspicious that deserves a human's attention, such as an orphaned value or a declared relationship the data contradicts. An inferred relationship is not a finding.
_Avoid_: Issue, alert, anomaly (as the general term)

**Role**:
What a table is for, inferred by an analysis run, exactly one per table: a lookup (a list of codes that rows are classified by), a junction (pairs the tables its Key references), a fact (each row is an event or transaction, or a line of one), a history table (each row is a version of another table's attribute over time) or an entity (a business object with its own identity). A kind of claim; no source declares one.
_Avoid_: Table type, purpose, classification

**Dead column**:
A column that is null in every row, or holds one value in every row of at least two. A kind of finding.
_Avoid_: Empty column, constant column

**Candidate**:
A key or relationship an analysis run considers before scoring and selection. A candidate that loses is recorded as a rival in the winner's evidence. One that nearly won, where nothing else did, is kept as an undecided claim. The others are not kept.
_Avoid_: Hypothesis, guess

**Containment ratio**:
The share of a candidate relationship's distinct, non-null dependent values that also appear in the referenced columns. Below 1.0, the missing values are orphans.
_Avoid_: Inclusion score, overlap

**Claim**:
An inferred key, inferred relationship, role or finding produced by an analysis run: the thing evidence supports and a verdict judges. Declared keys and relationships are not claims; they belong to the schema snapshot. Said without a tier, it means a claim the run selected.
_Avoid_: Result, prediction, inference

**Undecided claim**:
A key or relationship an analysis run nearly selected: it scored at least 0.2 but below the selection threshold, and the run selected nothing else for those columns. It is kept with its evidence and a plain reason so that a person can judge it. It is never counted as selected or exported, and another module may use it only once its verdict is an accept.
_Avoid_: Near miss, weak claim, suggestion

**Evidence**:
An observable fact that supports or weakens an inferred claim (an inferred relationship, an inferred key, a role, or a finding) or a suspect. For a claim, it includes the rival candidates for the same columns, with why the ones it beat lost.
_Avoid_: Reason, justification

**Verdict**:
A human's accept or reject decision on a claim, or in ContractBreaker on a Violation: there accept says the service is wrong, so the Violation is a defect, and reject says the Contract or the check is. It is a separate record and never changes the stored claim or Violation it judges, or its confidence. The latest verdict on a subject counts: it is shown on its claim and on later claims with the same subject in the same data source. In later runs of that data source, a claim whose latest verdict is a reject is lowered just below the selection threshold, so it is not selected again (a rejected key takes its relationships with it) and is not kept as undecided; it still shows among the winner's rivals. An accept never makes a run select a claim: an accepted undecided claim stays undecided, and other modules may then use it. The scoring model never learns from verdicts. In Pipeline Autopsy a verdict judges one suspect of one investigation (accept: that node was a cause of that failure); it never changes the ranking or the evaluation, and it does not carry forward: a later investigation of the same node and failure class shows it only as history. An accept also takes the judged workflow run out of the healthy runs that later investigations compare with.
_Avoid_: Review status, approval, label

**Evidence Graph**:
Everything DataFoundry knows about one data source, across all its schema snapshots and analysis runs: what the source declares, what was measured from it, and each claim with its evidence and verdicts. Every item says where it came from. It says what was known and why, over time; a SchemaGraph gives the joins of one run. It holds no owners, descriptions, tags or policies.
_Avoid_: Catalog, knowledge graph, metadata graph

**SchemaGraph**:
One analysis run's assets, keys and relationships as other modules read them: declared, selected and undecided ones together, each with its origin, tier, confidence and the verdict that counts now. It is a versioned contract, computed at each read and never stored.
_Avoid_: Join graph, ER model, claims (when read from another module)

**Database document**:
The offline page about one data source that is made to be sent to a colleague, drawn from one analysis run and the verdicts that count when it is written. It holds names and counts, never a value from the source or a confidence. Its open questions are the run's undecided claims and findings that no verdict has settled.
_Avoid_: Report (that is the run's own page, for the person who runs DataFoundry), catalog

**Shadow database**:
An empty scratch database the user names, where exported Keys and Relationships are tried as DDL on the snapshot's tables, with no data, and then rolled back. Never a data source or the app database.
_Avoid_: Staging database, test database

**Scoring model**:
The trained, versioned weights an analysis run uses to turn a candidate's features into a confidence. It is recorded on every analysis run.
_Avoid_: Classifier, weights, ML model

**Benchmark**:
A database with known ground truth that evaluation runs inference on, blind, after stripping its declared keys and foreign keys. Its ground truth is the declared Keys and Relationships; its undeclared-but-valid list holds Relationships it does not declare but that hold, each with a justification, and predicting one is neutral. Each of its tables also has a labelled role, with a justification.
_Avoid_: Test database, dataset, fixture

**Dirty variant**:
A copy of a stripped benchmark with orphaned values injected under a recorded subset of its true Relationships, one declaration it violates, one dead column, and one fault of each other Finding kind where the benchmark allows it. It measures how inference and Findings hold up under dirt; its manifest records what was injected.
_Avoid_: Corrupted copy, noisy benchmark

**SyntheticDataset**:
One generated copy of a DataSource, made by Data Mirage from one AnalysisRun's Keys and Relationships with a recorded seed, config and version. Its data is a new SQLite file, Parquet folder or PostgreSQL database, identified by a SHA-256; its record holds no rows, only the Fidelity of its generator and of the baseline, its Privacy risk, and aggregate charts of the source and the copy (binned shares, common labels, correlations). Immutable: generating again makes a new SyntheticDataset.
_Avoid_: Fake data, mock data

**DatasetVersion**:
A SyntheticDataset generated into a series: a line of SyntheticDatasets of one DataSource, named by the user. Each version records its series and its parent, the series' latest version when it was generated (none for the first). Its AnalysisRun and that run's SchemaSnapshot are its lineage, and its config diff is taken against its parent's config. A SyntheticDataset generated without a series is in none, and a version is as immutable as any SyntheticDataset.
_Avoid_: Revision, dataset snapshot, branch

**Scale**:
How many times its source's rows a SyntheticDataset's tables get; below 1 for a smaller copy. Each table's rule comes from its Role: lookups keep their row counts, entities and facts scale, and junction and history tables scale when a table they reference does. `--keep` keeps a table's count whatever its Role, and a table without a Role scales. Recorded in the SyntheticDataset's config with each table's rule.
_Avoid_: Size, multiplier, scale factor (TPC-H's own term for its data size)

**Text class**:
The shape Data Mirage infers for a text column it does not model (too many distinct labels): email, URL, postal code, phone, person name or free text. It picks the built-in generator, so values look like the source's without being taken from it. Its Evidence is the share of fitted values each class's pattern matches; the first class matching at least 80% wins.
_Avoid_: Semantic type, column type

**Fidelity**:
How close a SyntheticDataset is to its source, as named metrics in [0, 1] where 1 is identical: per column, per pair of columns, per Relationship (children per parent) and per pair of a parent's and a child's columns across a Relationship (cross pairs), and the share of the columns generated as unique that stay unique (uniqueness preservation). Two time measures sit beside them: for each pair of date columns ordered in every fitted source row, the share of the copy's rows that break the order (order-violation rate, where 0 is best), and each date column's weekday and month shares (seasonality). Never one overall score, and not evidence of privacy.
_Avoid_: Quality score, similarity score, accuracy

**Privacy risk**:
Bounded measurements of how much a SyntheticDataset reveals of its source, per table: exact copies, distance to closest record against held-out rows, a distance-based membership-inference test, and rare labels carried over. Reported with warnings, never blocking. Not a privacy guarantee or proof of anonymity.
_Avoid_: Privacy score, anonymity, privacy guarantee

**Privacy budget**:
The epsilon of Data Mirage's experimental `dp` generator, per table: one row's values change the probability of any noisy value shares and rank correlations of that table's modelled columns by at most a factor of e^epsilon. Value sets (labels and columns with at most 50 distinct values), ranges, decimal places, row counts, keys, links and the record are not covered (ADR 0013), so it is not a guarantee for a SyntheticDataset. Each `dp` generation from the same source spends it again: k datasets cost k times epsilon, `dataset eval`'s three seeds included, and nothing tracks the total.
_Avoid_: Privacy level, anonymity level

**Workflow**:
A named pipeline whose executions Pipeline Autopsy investigates. An OpenLineage namespace can hold many: the namespace and the name of the job that every other job run has as its parent, such as an Airflow DAG, identify one.
_Avoid_: Pipeline (as the entity), DAG

**WorkflowRun**:
One execution of a workflow. It is the subject of an investigation, which compares it with earlier healthy runs of the same workflow.
_Avoid_: Pipeline run, execution

**Job**:
One step of a workflow. Each execution of it is a job run inside a workflow run.
_Avoid_: Task, step, operation

**Check step**:
An optional look at the tables a job has just read and written, whose result the job's execution event carries. In the simulated workflow it is a Schema Archaeologist analysis of each join's tables, and the result is its broken-reference findings, as subject keys and counts. It is evidence for an investigation, and never passes or fails the run.
_Avoid_: ContractCheck, test, monitor

**ExecutionEvent**:
One event reported by a running workflow, stored exactly as received and never changed. Not one of DataFoundry's own log records.
_Avoid_: Log line, message

**Lineage dataset**:
A dataset a job reads or writes, as named in execution events. It is not a data asset: it belongs to a workflow's lineage, not to a data source's snapshot.
_Avoid_: Data asset, table

**LineageEdge**:
A link from a lineage dataset to a job that reads it, or from a job to a lineage dataset it writes.
_Avoid_: Dependency, edge (alone)

**Investigation**:
One traceable ranking of one failed workflow run against its earlier healthy runs, under a recorded algorithm version and configuration. Immutable: investigating again makes a new investigation.
_Avoid_: Analysis, diagnosis, autopsy (as the record)

**Suspect**:
A job run or lineage dataset that an investigation ranks as a possible root cause, with a failure class, a score and evidence that cites the execution events it came from. Every suspect is kept with its rank; the lower-ranked ones are the losers. A suspect is not a claim or a finding.
_Avoid_: Candidate, hypothesis, root cause (before it is confirmed)

**Narration**:
An optional plain-language account of an investigation's top suspects, written by a language model from their evidence and kept only if it passes checks against that evidence: one statement per suspect, the ranker's top suspect as the leading cause, each statement citing that suspect's own execution events and quoting only its numbers. A narration that fails the checks is stored as failed and never shown as an explanation. It never changes the investigation or its ranking. In Schema Archaeologist, a narration is a plain-language account of why one relationship was selected, written from its evidence during an analysis run that asks for it, and kept with its text only if every number and name it writes is in that evidence; it never changes the claim.
_Avoid_: Explanation (alone), summary, diagnosis, AI answer

**ModelInvocation**:
One call to a language model: the model and its digest, the prompt version, the temperature, the latency, the token counts, and the raw answer, valid or not, with the reason it was rejected.
_Avoid_: LLM call, prompt, completion

**Failure scenario**:
One failure of a known class injected at a known node of the simulated workflow, at a recorded magnitude. Its injected node and class are the ground truth an investigation's ranking is scored against. Not a benchmark: a benchmark is a database.
_Avoid_: Test case, fault. A Failure scenario is not an Incident.

**Incident**:
A Workflow's failed runs whose investigations name the same top suspect, node and failure class, each within a window of consecutive runs (3 by default) of the one before. Computed on demand from stored investigations and shown with its window; never stored, so it has no lifecycle and changes nothing it groups.
_Avoid_: Outage, alert, ticket

**RecoveryPlan**:
Advice on how to recover from one investigation's top suspect: which jobs to fix and rerun, in dependency order, read from the stored investigation by fixed rules under a recorded rules version. Nobody has checked it, every place that shows it says so, and DataFoundry never carries it out. Immutable: planning again makes a new plan, and the investigation never changes. An investigation with no suspect gets a plan with no steps and the reason. Not a Plan, which the Intent Compiler runs.
_Avoid_: Plan (alone), fix, remediation, runbook

**Contract**:
An API specification ContractBreaker tested, stored as an immutable record identified by the SHA-256 hash of its text. In the MVP, an OpenAPI 3.0 or 3.1 document.
_Avoid_: Spec (as the record), schema

**ContractRun**:
One ContractBreaker run of one Contract against one target, with its settings, seed, budgets and engine version.
_Avoid_: Test run, scan

**ContractCheck**:
A rule a response or a sequence of responses must meet: one of Schemathesis's checks, or one of ContractBreaker's own.
_Avoid_: Assertion, test, oracle

**Journal**:
Every request of a ContractRun in the order it was sent, by the engine or by ContractBreaker's own checks, without credentials; each answer is kept as its status and a hash of its body.
_Avoid_: Request log, history

**Violation**:
One failure of a ContractCheck on one operation in a ContractRun, deduplicated per check per operation, with its minimized reproduction and replay outcome as Evidence. It is called a defect only after a Verdict says the service, not the Contract, is wrong.
_Avoid_: Defect (before a Verdict), bug, failure

**Request**:
The words a person typed to ask Intent Compiler for something. The front end turns it into an Intent; it is never run.
_Avoid_: Prompt, query, intent (as the text)

**Intent**:
What Intent Compiler compiles: one DataSource and an ordered list of Steps in the typed IR, written by hand or produced from a Request. Immutable, identified by the SHA-256 hash of its canonical JSON.
_Avoid_: Workflow (Pipeline Autopsy's), program, script, query

**Step**:
One named Operation in an Intent, with its inputs (earlier Steps, or a table for a read) and its arguments.
_Avoid_: Job (Pipeline Autopsy's), task, node

**Operation**:
One of Intent Compiler's fixed kinds of Step, such as read, filter, join, aggregate, check or export.
_Avoid_: Function, command, tool

**Plan**:
An Intent checked against one SchemaSnapshot, optimized and compiled, with each Step's output type and what it reads and writes. It is what a person sees, approves and runs.
_Avoid_: Execution plan (as a database's), query plan

**ExportDatabase**:
A new DuckDB or SQLite file that an `export` Step writes, holding one table, `data`, with the Step's rows. It is always in an export folder of its own, so it is never a DataSource that is being read, and nothing is added to it later.
_Avoid_: Target database, output database, sink

**Approval**:
A person's yes to one Plan, identified by its hash, recorded with who gave it and when. A run needs one when the Plan came from a Request or exports.
_Avoid_: Sign-off, confirmation, Verdict

**PlanRun**:
One execution of a Plan, with its trace ID, events and outcome.
_Avoid_: WorkflowRun (Pipeline Autopsy's), job run, execution
