> Historical background. Where this differs from the decisions in `.wayfinder/` and `docs/adr/`, those win.

1. Pipeline Autopsy — AI-assisted data incident investigation
Strong fit for data engineering
 Data systems / agents


One-liner: A local-first incident investigation platform that reconstructs how a data pipeline failed, identifies the earliest suspicious event, and proposes a verified recovery plan.

Why it's impressive
- Demo: Deliberately break a multi-stage ETL pipeline. Watch the system trace the failure backward through ingestion, transformation, validation, and downstream tables, then identify the likely root cause.
- Engineering: Event sourcing, data lineage, anomaly detection, causal dependency analysis, incident correlation, and deterministic recovery workflows.
Why it's novel

The cliché is an AI dashboard that summarizes pipeline errors. This instead builds an incident reconstruction engine. It combines historical execution metadata, dependency graphs, data-quality violations, and temporal anomalies to determine what actually went wrong.

The LLM is an investigator, not the source of truth. Root-cause candidates must be supported by observable evidence.

How it runs on $0
- Python, FastAPI, PostgreSQL or SQLite.
- Dagster or a custom lightweight pipeline simulator.
- NetworkX for dependency graphs.
- DuckDB for analytical queries.
- Isolation Forest and statistical anomaly detection.
- Ollama with a quantized Qwen or Llama model for explanations.
- Synthetic pipeline failures generated locally.
Hardest problems
1. Distinguishing root causes from downstream symptoms.
2. Reconstructing pipeline state from incomplete or inconsistent execution metadata.
3. Ranking competing explanations without allowing the LLM to invent evidence.
MVP scope
- Simulate a pipeline with 5–8 dependent transformations.
- Generate execution logs, data-quality metrics, and lineage.
- Inject 10 predefined failure scenarios.
- Build a root-cause ranking engine with evidence references.
- Generate a recovery recommendation and validate it against the simulator.
Stretch: Automatically execute approved recovery plans with rollback support.

Show-off assets
- 60-second video of a deliberately broken pipeline being diagnosed.
- Interactive lineage graph with the failure propagation highlighted.
- Incident investigation report with evidence-backed root causes.
- Evaluation table: root-cause top-1 accuracy, top-3 accuracy, false-positive rate, and investigation latency.
Ratings: Difficulty 4/5 · Demo wow-factor 5/5 · Novelty risk: Medium.


2. Schema Archaeologist — Database structure and behavior discovery
Strong fit for data engineering
 Structured data / intelligence


One-liner: A database analysis engine that reverse-engineers undocumented databases, infers relationships and business entities, and identifies suspicious structural and behavioral inconsistencies.

Why it's impressive
- Demo: Connect it to an unfamiliar database. Watch it reconstruct an entity relationship graph, identify probable foreign keys, infer table purposes, and highlight suspicious relationships.
- Engineering: Statistical profiling, schema inference, graph analysis, semantic classification, and explainable confidence scoring.
Why it's novel

The cliché is a database documentation generator.

Schema Archaeologist goes further: it discovers relationships that aren't explicitly declared, identifies denormalized structures, detects possible historical-data issues, and reconstructs probable business entities.

Its central mechanism is statistical and structural inference, not LLM-generated descriptions.

How it runs on $0
- Python, SQLAlchemy.
- PostgreSQL, SQLite, DuckDB connectors.
- Pandas and Polars.
- NetworkX for relationship inference.
- Local sentence-transformer embeddings for column-name similarity.
- Ollama for business-level explanations.
- Synthetic databases with known ground truth.
Hardest problems
1. Inferring relationships when naming conventions are inconsistent.
2. Differentiating coincidental value overlap from genuine relationships.
3. Assigning meaningful confidence scores to inferred schema relationships.
MVP scope
- Connect to PostgreSQL and SQLite.
- Profile columns, nullability, cardinality, and value distributions.
- Infer candidate primary and foreign keys.
- Construct an entity relationship graph.
- Identify suspicious tables and relationships.
Stretch: Generate migration recommendations and automatically validate them against a shadow database.

Show-off assets
- Live database reverse-engineering demonstration.
- Automatically reconstructed ER diagram.
- Confidence-ranked relationship report.
- Ground-truth benchmark measuring precision and recall of inferred relationships.
Ratings: Difficulty 4/5 · Demo wow-factor 5/5 · Novelty risk: Medium.


3. Data Mirage — Synthetic data realism auditor
Strong data engineering crossover
 Applied ML / synthetic data


One-liner: A synthetic data generation and auditing platform that creates realistic relational datasets while measuring whether the generated data preserves the statistical properties and relationships of the original.

Why it's impressive
- Demo: Give it a small relational dataset. Generate a larger synthetic version and visually compare distributions, correlations, relationships, anomalies, and privacy risks.
- Engineering: Statistical modeling, dependency preservation, conditional generation, privacy analysis, and multi-table consistency validation.
Why it's novel

The cliché is using Faker to generate dummy records.

Data Mirage focuses on preserving the underlying structure of real data. It identifies statistical dependencies, generates related tables, and evaluates whether the synthetic dataset is actually useful for development and testing.

How it runs on $0
- Python, Polars, DuckDB.
- SDV community tools or custom statistical generators.
- Scikit-learn and SciPy.
- NetworkX for relational dependencies.
- SQLite/PostgreSQL.
- Optional local LLM for semantic column classification.
- Locally generated datasets with controlled statistical properties.
Hardest problems
1. Preserving cross-table relationships and conditional dependencies.
2. Avoiding unrealistic combinations of individually plausible values.
3. Measuring privacy leakage and statistical utility without overstating guarantees.
MVP scope
- Support three related relational tables.
- Infer column distributions and foreign-key relationships.
- Generate synthetic records.
- Compare original and synthetic distributions.
- Evaluate correlation preservation, referential integrity, and simple membership-inference exposure.
Stretch: Generate synthetic time-series transaction data while preserving temporal patterns and seasonality.

Show-off assets
- Original-versus-synthetic dataset comparison.
- Interactive relationship graph.
- Statistical fidelity report.
- Referential integrity and privacy-risk metrics.
Ratings: Difficulty 4/5 · Demo wow-factor 5/5 · Novelty risk: Medium.

4. Intent Compiler — Natural language to verified executable workflows
Excellent AI engineering demonstration
 Compilers / agents / developer tooling


One-liner: A constrained execution engine that translates natural-language operational requests into typed, inspectable workflows, validates their semantics, and executes them through deterministic tools.

Why it's impressive
- Demo: Type "Find customers with overdue invoices, group them by region, calculate total outstanding balances, and export a report." Watch it compile the request into an execution graph, validate types and permissions, execute it, and produce a verifiable result.
- Engineering: Compiler architecture, intermediate representations, static analysis, type checking, execution planning, sandboxing, and deterministic evaluation.
Why it's novel

The cliché is an AI agent that translates English into SQL.

Intent Compiler treats natural language as a source language and operational workflows as a target language. It introduces an intermediate representation (IR), type system, validation passes, and deterministic execution engine.

The LLM is effectively a probabilistic front end to a conventional compiler.

How it runs on $0
- Python.
- Pydantic for typed intermediate representations.
- Lark for parsing and grammar validation.
- DuckDB for analytical execution.
- SQLite for metadata and execution history.
- Ollama with a small instruction-tuned model.
- FastAPI and React for the interface.
Hardest problems
1. Converting ambiguous natural language into an unambiguous typed representation.
2. Detecting semantic errors before execution.
3. Safely executing generated workflows while preserving deterministic behavior.
MVP scope
- Define a small workflow language with 10–15 operations.
- Build a typed intermediate representation.
- Convert natural language into the IR using a local model.
- Implement static validation and permission checks.
- Compile valid workflows into deterministic execution plans.
- Display the plan before execution.
Stretch: Add workflow optimization, such as eliminating redundant operations and reordering safe transformations.

Show-off assets
- Animated natural-language-to-IR-to-execution pipeline.
- Interactive workflow graph.
- Type-checking failures with explanations.
- Execution trace and reproducibility report.
- Benchmark of structured-output validity and semantic execution accuracy.
Ratings: Difficulty 5/5 · Demo wow-factor 5/5 · Novelty risk: Medium.


5. ContractBreaker — Autonomous API adversarial testing
Excellent backend portfolio project
 Developer tooling / testing


One-liner: A testing engine that discovers undocumented API edge cases, generates adversarial requests, and automatically minimizes failing inputs into reproducible test cases.

Why it's impressive
- Demo: Give it an API specification and a running service. It discovers an unexpected failure, reduces the problematic request, and produces a regression test.
- Engineering: Property-based testing, schema inference, mutation testing, stateful fuzzing, test minimization, and differential testing.
Why it's novel

The cliché is an LLM that generates unit tests from source code.

ContractBreaker treats an API as an unknown system whose behavioral contract must be experimentally discovered. It looks for inconsistencies between documented behavior, observed behavior, and expected invariants.

The LLM generates test hypotheses, but deterministic test infrastructure decides whether they pass.

How it runs on $0
- Python, FastAPI, Hypothesis, Schemathesis.
- OpenAPI specifications.
- Docker Compose for isolated target services.
- SQLite for test history and discovered behaviors.
- Ollama for generating test hypotheses and interpreting failures.
- Deterministic mutation operators that do not require AI.
Hardest problems
1. Generating meaningful stateful request sequences instead of random garbage.
2. Distinguishing genuine defects from invalid expectations.
3. Minimizing a multi-request failure into the smallest reproducible test case.
MVP scope
- Support REST APIs with OpenAPI specifications.
- Implement boundary-value, type, nullability, and sequence mutations.
- Track request/response pairs.
- Detect schema violations, unexpected status codes, and invariant failures.
- Automatically minimize failing requests.
Stretch: Generate a GitHub-ready regression test and CI report.

Show-off assets
- Video showing a previously unknown API defect being discovered.
- Failing request minimized from 30 operations to 2.
- Test coverage and mutation detection dashboard.
- Benchmark across three deliberately vulnerable sample APIs.
Ratings: Difficulty 4/5 · Demo wow-factor 5/5 · Novelty risk: Medium.


How I'd position these projects professionally
I would avoid presenting them as three unrelated AI applications.

Instead, position them as evidence of three complementary engineering capabilities:
Project	Capability demonstrated
Intent Compiler	Building reliable AI execution systems
Pipeline Autopsy	Building intelligent data infrastructure
ContractBreaker	Building autonomous software testing systems

Together, these demonstrate that you can design systems where AI is a component of a larger, dependable architecture rather than the entire product.
A few strategic recommendations
1. Make evaluation a first-class feature.

Every project should have a reproducible evaluation suite, ground-truth datasets, measurable success criteria, and documented failure cases.

A project with 85% measured accuracy on a meaningful benchmark is much more credible than one that simply claims to be intelligent.

2. Make local inference a deliberate architectural decision.

Demonstrate:
- Quantized model selection.
- Structured output validation.
- Retry and fallback strategies.
- Caching and deduplication.
- Resource-aware execution.
- Deterministic execution wherever possible.
These are interesting engineering problems in their own right.

3. Don't build all at once.

Build one exceptionally polished project rather than ten unfinished prototypes. A good target is a 6-week MVP followed by 1–2 weeks of evaluation, documentation, deployment, and demonstration preparation.

4. Make the repository as impressive as the demo.

For each project, include:
- Architecture decision records (ADRs).
- System architecture and sequence diagrams.
- Explicit module boundaries.
- Unit, integration, and end-to-end tests.
- Benchmark and evaluation methodology.
- Failure-mode documentation.
- CI pipeline.
- Reproducible local setup.
- A concise engineering trade-offs document.
One additional consideration: standalone AI agent debugging and replay tooling is already an increasingly populated category, so I would avoid making that your flagship project without a much more differentiated contribution.
