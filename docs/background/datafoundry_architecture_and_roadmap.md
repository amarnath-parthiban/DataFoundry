> Historical background. Where this differs from the decisions in `.wayfinder/` and `docs/adr/`, those win.

# DataFoundry: Architecture, Product Strategy, and Implementation Roadmap

> **A unified AI-assisted data engineering and operational intelligence platform**
>
> This document consolidates the product strategy, architecture, module designs, tooling recommendations, repository structure, evaluation strategy, and implementation roadmap for building five interconnected portfolio projects.

---

## Table of contents

1. [The overall vision](#1-the-overall-vision)
2. [Build together or sequentially?](#2-build-together-or-sequentially)
3. [Shared platform architecture](#3-shared-platform-architecture)
4. [Designing the five modules](#4-designing-the-five-modules)
5. [Existing products and repositories](#5-existing-products-and-repositories)
6. [AI development tools and skills](#6-ai-development-tools-and-skills)
7. [Shared evaluation and observability](#7-shared-evaluation-and-observability)
8. [Repository structure](#8-repository-structure)
9. [Implementation roadmap](#9-implementation-roadmap)
10. [Immediate action plan](#10-immediate-action-plan)
11. [Architectural traps to avoid](#11-architectural-traps-to-avoid)
12. [Portfolio positioning](#12-portfolio-positioning)

> **About the visuals:** The original chat response used dynamically rendered reference images. Those rendered image assets are not available as downloadable source files, so this Markdown version preserves the visual intent with Mermaid diagrams and links to the relevant products and repositories. Mermaid diagrams render on GitHub and in many Markdown viewers.

---

# 1. The overall vision

I strongly recommend building these five projects as **one integrated platform, developed sequentially**, rather than five independent applications or five projects developed simultaneously.

There is an opportunity to create something more impressive than five portfolio projects: a miniature, AI-assisted data engineering platform that demonstrates the lifecycle of building, understanding, testing, operating, and governing data systems.

The five projects are complementary:

1. **Schema Archaeologist** understands the data.
2. **Data Mirage** creates realistic data for development and testing.
3. **ContractBreaker** validates whether systems behave correctly.
4. **Intent Compiler** translates operational requirements into executable workflows.
5. **Pipeline Autopsy** investigates failures and improves operational reliability.

They can share a common infrastructure, metadata model, execution engine, evaluation framework, and developer experience.

Give the overall platform its own identity and treat the five applications as independently usable modules.

## Platform concept

**DataFoundry** — an intelligent engineering environment for understanding, building, validating, and operating data systems.

```mermaid
flowchart TB
    subgraph Platform["DataFoundry — shared platform foundation"]
        META["Metadata & lineage"]
        AI["AI execution engine"]
        EVAL["Evaluation framework"]
        ORCH["Workflow orchestration"]
        OBS["Observability"]
        GOV["Security & governance"]
    end

    subgraph Modules["Five product modules"]
        SA["1. Schema Archaeologist<br/>Data discovery"]
        DM["2. Data Mirage<br/>Synthetic data"]
        CB["3. ContractBreaker<br/>Testing & validation"]
        IC["4. Intent Compiler<br/>Reliable AI execution"]
        PA["5. Pipeline Autopsy<br/>Operations & reliability"]
    end

    subgraph Foundation["Shared data engineering environment"]
        PG["PostgreSQL"]
        DUCK["DuckDB"]
        OBJ["S3-compatible storage"]
        DBT["dbt"]
        DAG["Dagster / Airflow"]
        OL["OpenLineage"]
    end

    Platform --> Modules
    Modules --> Foundation
    SA --> DM
    SA --> CB
    DM --> CB
    SA --> IC
    CB --> IC
    IC --> PA
    CB --> PA
```

The modules should communicate through explicit interfaces and shared metadata, not by importing each other's internal implementation.

For example:

- Schema Archaeologist discovers a table and its probable relationships.
- Data Mirage uses that schema to generate realistic synthetic records.
- ContractBreaker tests the resulting dataset and the APIs that expose it.
- Intent Compiler creates a validated workflow that moves and transforms the data.
- Pipeline Autopsy monitors that workflow and diagnoses failures.

This creates a coherent demonstration of an entire data engineering lifecycle.

---

# 2. Build together or sequentially?

## Recommendation: design together, build sequentially, integrate continuously

There are three approaches worth distinguishing:

| Approach | Assessment |
|---|---|
| Five independent applications | Too much duplicated infrastructure and inconsistent architecture. |
| Five applications simultaneously | Too much context switching and integration risk for one developer. |
| One platform, sequential modules | Best balance of reuse, quality, and achievable scope. |

Do not build the entire shared platform upfront. That risks spending weeks building abstractions that none of the applications actually need.

Instead, use a vertical-slice approach: build a small foundation, complete one module, extract the reusable infrastructure, and then move to the next.

## Recommended implementation order

```mermaid
flowchart TD
    A["1. Schema Archaeologist<br/>Metadata, discovery, profiling"]
    B["2. Data Mirage<br/>Synthetic data and dataset versioning"]
    C["3. ContractBreaker<br/>Contracts, testing, failure minimization"]
    D["4. Intent Compiler<br/>Typed workflows and deterministic execution"]
    E["5. Pipeline Autopsy<br/>Observability and incident intelligence"]

    A --> B --> C --> D --> E
```

### 1. Schema Archaeologist — build first

Establishes the platform's understanding of databases, tables, columns, relationships, profiling, and metadata. It becomes the foundation for the other modules.

### 2. Data Mirage

Builds directly on discovered schemas and profiling information. Establishes synthetic data generation, statistical evaluation, and dataset versioning.

### 3. ContractBreaker

Uses discovered schemas and generated datasets to test APIs, data contracts, and pipeline outputs. Establishes validation and testing infrastructure.

### 4. Intent Compiler

Introduces the typed workflow language and deterministic execution engine. It can now operate on the assets, datasets, and tests established by the previous modules.

### 5. Pipeline Autopsy — build last

Integrates execution history, validation results, lineage, and workflow metadata to reconstruct incidents. It becomes the capstone because it benefits from practically everything built before it.

| Module | Reusable capability introduced |
|---|---|
| Schema Archaeologist | Metadata and asset discovery |
| Data Mirage | Dataset generation and versioning |
| ContractBreaker | Validation and testing |
| Intent Compiler | Workflow execution |
| Pipeline Autopsy | Observability and incident intelligence |

This order progresses from relatively deterministic engineering toward increasingly sophisticated AI-assisted behavior.

---

# 3. Shared platform architecture

## 3.1 Architectural style

Use a **modular monolith with independently executable workers and modules**.

Five applications do not justify five independently deployed backend services, five databases, and five sets of infrastructure.

This provides:

- Clear separation of responsibilities.
- Shared domain models and metadata.
- Independent module development.
- Shared authentication, logging, and execution infrastructure.
- Lower infrastructure overhead.
- A straightforward path to extracting services later if needed.

## 3.2 Recommended technology stack

| Layer | Recommendation | Purpose |
|---|---|---|
| Backend | Python + FastAPI | API and application services |
| Frontend | React + TypeScript | Unified workbench |
| UI components | shadcn/ui | Consistent interface |
| Graph visualization | React Flow | Lineage, workflows, dependencies |
| Primary database | PostgreSQL | Metadata, executions, configurations |
| Analytical engine | DuckDB | Profiling, validation, analytical workloads |
| Data processing | Polars + PyArrow | Efficient dataframe and Parquet operations |
| ORM | SQLAlchemy 2 | Database abstraction |
| Migrations | Alembic | Schema evolution |
| Validation | Pydantic v2 | Typed contracts and schemas |
| LLM runtime | Ollama | Local model execution |
| LLM integration | PydanticAI or lightweight custom adapter | Structured model interactions |
| Orchestration | Dagster integration | Pipeline execution and asset orchestration |
| Lineage | OpenLineage | Standardized lineage events |
| Observability | OpenTelemetry | Traces, metrics, and logs |
| Testing | Pytest + Hypothesis | Unit, integration, and property-based testing |
| Packaging | Poetry | Python dependency and environment management |
| Infrastructure | Docker Compose | Reproducible local environment |
| CI/CD | GitHub Actions | Automated testing and quality checks |

Use DuckDB alongside PostgreSQL rather than trying to make one database serve both purposes. PostgreSQL handles application state; DuckDB handles analytical workloads. DuckDB is embedded, supports Parquet directly, and avoids requiring another analytical database server.

For orchestration and lineage, Dagster and OpenLineage are useful reference points. Dagster is asset-oriented, while OpenLineage provides a standardized representation of jobs, runs, and datasets.

## 3.3 Shared domain model

Rather than having every application invent its own representation of tables, datasets, jobs, and execution results, establish a shared domain model.

Start with these entities:

| Entity | Responsibility |
|---|---|
| Workspace | Project or environment boundary |
| DataSource | Database, API, file storage, or external system |
| DataAsset | Table, view, file, API endpoint, or other data object |
| SchemaSnapshot | Versioned representation of an asset's structure |
| ColumnProfile | Statistics and inferred properties |
| Relationship | Foreign keys and inferred relationships |
| DatasetVersion | Versioned generated or imported dataset |
| DataContract | Expected structural and behavioral properties |
| Workflow | Executable sequence of operations |
| WorkflowRun | Individual execution instance |
| Job | Unit of pipeline execution |
| LineageEdge | Relationship between data assets and operations |
| ExecutionEvent | Timestamped event from a running operation |
| Finding | Detected anomaly, defect, or violation |
| Evidence | Supporting information for a finding |
| Incident | Grouped operational failure |
| ModelInvocation | LLM request, response, latency, and evaluation metadata |

### Simplified entity relationships

```mermaid
flowchart TD
    DS["DataSource"] --> DA["DataAsset"]
    DA --> SS["SchemaSnapshot"]
    DA --> CP["ColumnProfile"]
    SS --> REL["Relationship"]
    SS --> DC["DataContract"]
    DC --> WF["Workflow"]
    WF --> WR["WorkflowRun"]
    WR --> EV["ExecutionEvent"]
    EV --> FI["Finding"]
    FI --> EVI["Evidence"]
    FI --> INC["Incident"]
    WR --> MI["ModelInvocation"]
```

The most important relationships should be versioned and many-to-many where appropriate.

### Make historical records immutable

A particularly important design decision:

- Schema snapshots should be immutable.
- Dataset versions should be immutable.
- Execution events should be append-only.
- Findings should retain their original evidence.
- Recovery attempts should not overwrite original incident data.

If a table changes, create a new schema snapshot rather than overwriting the old one.

If a pipeline runs again, retain the previous run.

If an AI agent proposes a recovery, preserve the original finding and proposal.

This historical information makes incident investigation, reproducibility, and meaningful evaluation possible.

## 3.4 Shared infrastructure versus module-specific logic

| Shared platform | Owned by individual modules |
|---|---|
| Database connections | Schema inference algorithms |
| Metadata storage | Synthetic generation algorithms |
| Event ingestion | Adversarial test generation |
| Workflow execution primitives | Natural-language compilation |
| LLM adapter | Root-cause ranking |
| Evaluation harness | Module-specific evaluation metrics |
| Logging and tracing | Domain-specific visualizations |
| Authentication and permissions | Module-specific approval rules |
| Artifact storage | Module-specific reports |

Do not let the shared platform become a dumping ground for every abstraction you might eventually need. Promote functionality into shared infrastructure when at least two modules genuinely need it.

---

# 4. Designing the five modules

## 4.1 Schema Archaeologist — Data discovery and intelligence

**Core capability:** Understand unfamiliar data systems.

Suggested visual references:

- [OpenMetadata](https://github.com/open-metadata/OpenMetadata)
- [DataHub](https://github.com/datahub-project/datahub)
- [Marquez](https://github.com/MarquezProject/marquez)

[Explore the Lineage View | Official Documentation](https://images.openai.com/static-rsc-4/SMgWfDp7K-7dGSmHWMA7CkE6_NHBIslk5F-FK3Yw4MuhiH7Dn-qkoK-RgZtR1tk_2a1rIPctia3mO43u62p-UPIwkV4s-y0u8YiiPbUWZy-7YTldlat9DGQ5WLWN7A8MyCiSbJDlPds5OG929olWvmb7Rr84x1eXRrdmyYviVWs?purpose=inline)

[DataHub | Modern Data Catalog & Metadata Platform](https://images.openai.com/static-rsc-4/9U4mmysF4r1oHccd9cStOnPgILRCSsjoIrmIaxPd5WeXwjKcyQru58BVTyjXgXpxSfcnFbU3bPp9MTvbacfsEKc-hL-EZRoHN49-8Cmh05bM6UjEtp9xkZI_oCqqRJFl6MFdqb4-Gzrj1LRUoIdD29F_9Je5wkq3GTMH-u5Pak4?purpose=inline)

[Entity Relationship Diagram | DBCode](https://images.openai.com/static-rsc-4/p3Wrp3wuO4rjZ4VB7dNSeDkMV404CQM0ALdENAEZNew0hJ6fgXths-jW2kzumahjdve49umNsEbm5IxWRfC-5zgFmtnjY1YQvbBokxjIwdSeqsZAJ4kWF0mVIpcc-8h3CKoDJpZzyQs6U65AkmI5TFM6m0Z66GXoYq0y8BaOC-0?purpose=inline)

[Managing and Editing Table Constraint in OpenMetadata](https://images.openai.com/static-rsc-4/Vjmhcqz8xjGNgwHp8f3Zpmqlda7GHgZQ8BaUyAn6M2psVm2SjszqatN5e-4dmQPuBQ5vkFVFMnhl88ubcB1W53LnFcqegdR_zxKezBZPtmZDmp7kkw-CpQqVcEa5_-6MB8QJQqh_UYRY_E0NIdzLKl3aRSNTFR9K86MA_5QPYME?purpose=inline)

[End-to-End Data Discovery, Observability, and Governance on AWS with LinkedIn’s Open-source DataHub | by Gary A. Stafford | Medium](https://images.openai.com/static-rsc-4/WFeQ3XooDssMpUp8Pa23fLG1fwkA10OF2SK5vpuTu8QiBeaYuaJujQYWmbQ7Azibiic2fz6wWq-97DVodeRWbr0JyAws45gCoJEzL-_EWpRsxi_g84RS0re7UDk8LixAiMo5v8CpGCBPjekEBh0FNuLobuf9ret73jBFsMUJpgs?purpose=inline)

[dbdiagram.io vs Azimutt, which database tool is right for you?](https://images.openai.com/static-rsc-4/6SvT1zyhubGkceMUccAM36hbQTKSzpbXKWbYWIHuPdI_84mDr9yVLS6FpX4ThhsbhCnClcs56xjCIiT8G0tpNDqvJKdCX3YAGAvfhpz1s7-t196ortodVwlCxX4qYWdEmBGn_Xdp6cEPZxvwP0Ew3tYwyxj-X9Q9sFMjrqUbs_8?purpose=inline)

[Overview of Data Assets | Official Documentation](https://images.openai.com/static-rsc-4/-QKocYPTgA0UaDz7KUTstw4eJD7dxuEKGFuIh0Zm6HVicPKzmGgxQw4JtS0MkPvtdoYAa_j8M0DFKqzCXFIimWm-yJtabLFT4eNGPaRf71mNHUNis6mN-9PhsMi62ovgNKX7rbB3-DUkXvLNqyg9H6a51WgSJYzBuWBtb9QGDE0?purpose=inline)

[【数据沿袭】列级沿袭来到 DataHub](https://images.openai.com/static-rsc-4/Qjk7bBSFkdVqUkBMuQ4KiR60gYJmWTSoD7SAIrMwX7r1olj9EcdaJAEOFJZ585_RD3VROs67U1WyNZMbGx5vbYqPTU7xps3_Y4pniG-29JU314mEw5OvFSt3mfTQ0i6rNVCg4B3abqecIkdabrbgvvWs2DY4tA2heY_lu_UaMBM?purpose=inline)

[Top 7 tools to create an Entity Relationship Diagram (ERD), 2025](https://images.openai.com/static-rsc-4/TlUIlr2ttnAIbZRshiZ1pLKZYqMyrJ9cpTCny_KG9t42oc_x1ZVZAGi05F-V8KHtAw4U2kDxZzFSMzHbdgeRGMBj8xUeBN0m901hl3jrk83Y3u95fxYFwlvBcR8wZK5g4MxTZYj_7oEabwfGODqXMwoS3VbD3sgOzlq3KzPhY1Q?purpose=inline)

[dbt to DataHub: A guide to metadata ingestion | datashift.eu](https://images.openai.com/static-rsc-4/zdEpHHkvm8n8sdSUwAB7o79hdrwpY7qkA2Y4F2NpEG55f4IAkBeQbYbRIXlZos5eDaxa8xOTSRwLbYv2duDK0pKA3RV8Z-toRKZaDNEefAyEIr3jMoOPLo2hVPPsY-p8MQOpsg4CSFOZ7-47YSj7Qm7o_WEvT03SwBbk_kehUmE?purpose=inline)

[Schemas – SqlDBM](https://images.openai.com/static-rsc-4/vyq0IAZuFQ0xr48Qg4-McYbdzEPsfMEjpeWHtI_yjl_3OkAwhP4AlLl0c7Uhae_zDY1KkpgIOwQrLbJ9Y773tsF7Md6agoGW7WrVIZbKASn9fT-YzIHv0GttXr95pw7p_gBXlXxNTK0Xp3Awa6l8Z9K7eMXXFzGZM5nS7n9icEg?purpose=inline)

[OpenMetadata: #1 Open Source Context Layer](https://images.openai.com/static-rsc-4/7lb-8CWU8sRXbsDuT9oBQiHCzUyTTGXc_X0dBWZWR8mMF9SvhleeQ1XhOKexnszJH1qT7aSgLLybcqxGj9h_NQ3OmgwM7nTovKXE9NhbH1zTh2K0kyRRH1JmEo5rWv6D9967wueU1tK4ekd6Z5J2ixzO3AjoiL6ZENcJ_rdR1dc?purpose=inline)


### Core capabilities

| Capability | Function |
|---|---|
| Schema discovery | Extract tables, columns, constraints, types, indexes |
| Data profiling | Cardinality, nullability, distributions, uniqueness |
| Relationship inference | Identify probable primary and foreign keys |
| Semantic discovery | Infer column meanings, entities, and business context |

The differentiating feature should be a confidence-ranked inference engine.

Example:

- `customer_id` has a 99.9% uniqueness rate.
- `orders.customer_id` has a 96% value overlap with `customers.customer_id`.
- Both columns have compatible types.
- Their naming similarity is high.

The system proposes a relationship and explains its confidence using evidence.

### MVP

- PostgreSQL and SQLite discovery.
- Column profiling.
- Inferred relationships.
- Interactive ER diagrams.
- Versioned schema snapshots.

### Defer

- Hundreds of database connectors.
- Enterprise cataloging.
- Full-blown semantic search.

### Useful baselines

| Product / repository | What to study |
|---|---|
| [OpenMetadata](https://github.com/open-metadata/OpenMetadata) | Metadata architecture, discovery, lineage, governance |
| [DataHub](https://github.com/datahub-project/datahub) | Metadata graph, ingestion, relationships |
| [Marquez](https://github.com/MarquezProject/marquez) | Dataset and job metadata |
| [SQLAlchemy](https://github.com/sqlalchemy/sqlalchemy) | Database introspection and abstraction |
| [SQLGlot](https://github.com/tobymao/sqlglot) | SQL parsing and schema-aware analysis |

OpenMetadata is particularly worth studying because it brings together technical metadata, data quality, lineage, ownership, policies, data contracts, and AI context.

## 4.2 Data Mirage — Synthetic data engineering

**Core capability:** Generate development-ready data without requiring production data.

Suggested visual references:

- [SDV](https://github.com/sdv-dev/SDV)
- [Faker](https://github.com/joke2k/faker)
- [Great Expectations](https://github.com/great-expectations/great_expectations)

[SAS Data Maker | SAS](https://images.openai.com/static-rsc-4/NUxYKYpLuyu0ja9jYQROowSKEh0c34lnc7a9-z1QC-dWMgGju0TL2LeXcLvmXBA5UPLsO5NWgbqsdl7kdJKNt7BUUuJbGkeXWvrxGWRsU9SYYDfqrl0Gp6cqS8sJdaiNOEuMRQvtGq7chTeJQm7ULuT--OThhBxOArk5bkJveH8?purpose=inline)

[High-Fidelity Synthetic Data Generation | Stats-IQ](https://images.openai.com/static-rsc-4/iRBpbPc7urhWpTTFCwTuPqbjWjHmrrLobA9EdiHnLToXw2uZN8AlxuqNvhb1E8WAB-Qf90I1o83Rm5RQ6FE8eBp5PGB0ZJ0ZGbXbPOElhnLtdc-udBER-7uMmzK-CJj2Odj5r5PhLqeIUn6WELcKqmASUpRsM5KE53TINr481hw?purpose=inline)

[How to create your first Synthetic Data generator for databases - YData Fabric](https://images.openai.com/static-rsc-4/CGeiPPHSp2eFwL8y78LWaBr1-pTYvUGw1XaN3PcNJho0ONhoADamKIgO6WEVmoFcH5MrW60ug8Dlwa1rf20fOgrDoaRZhK7W-nSOTnj0xGy6QtbrSfAFlQ12Z_DdPi4yxO0ilywduyqEoYP_Imi15rY0_ymGFjFwD086mRQZw7w?purpose=inline)

[Hazy](https://images.openai.com/static-rsc-4/cMExLUjjVUf0Iw-e_1Yv1Mg4OjADVpDJpa2vwLufQgUCBizIWeHUfJObAq21lzjFD3Fe-EX4Si53JxQpKi4k44oRDb8m8-cfpJjj8tzZj1R72k1h9_h0U9VQpb3Hs-88XiRlREjt2edQqsZiqBeCOHvSEHwZGxzJ-4YvOIzmOvM?purpose=inline)

[MCP-powered Synthetic Data Generator](https://images.openai.com/static-rsc-4/Pw4i8c_IBdROyrwg8zV9TR5-dEsQD0dPvGxy_4gsqSDblyev733Thw7c_B_2Y5th_mTQ59HdHbVHVGhrse0pI_Qqlyne8AFsjH9w51p00XHyc0yexCoeyvqEi4XWqwL3sHnxX4VBW9zUdp-E16SB34YiUKlq4uCuJa2Ua9aZFcU?purpose=inline)

[Synthetic Data for Better Machine Learning | Databricks Blog](https://images.openai.com/static-rsc-4/xF8CUV6lWq2hcDa1TUop_wbFTr1RtDhql2rPsP_f-b7fc1poohVST17wW6a2dPtda-ZhR_oMpMWLzqJkz_uEp4TQ7io7QdEDGtfY-Yg6yF1Cn1tacX4P2zb_sjjMmhCSxSI_dSWzeEH9Y5aX557UfGDS30tIkCcikgUFD01j1ww?purpose=inline)

[Brella design system • Dinuka Lankaloka](https://images.openai.com/static-rsc-4/rYhRy4nVlLyU6LMprkpKZ2sq4oDPWKOUE82tNvTwZKD1YCMnZtU-HhBJBi53NNKWX1KiUPTNU1u-Pk7nU3l2CcC1BmlV2nV9gEuaVqoozf0YOQX3V3hErSWVrQnGpe8qzZmja5vskGYAGmVPKaCCYdgs2cVil91if4Ht6KI5cSU?purpose=inline)

[Synthetic Data Blueprint (SDB): A modular framework for the statistical, structural, and graph-based evaluation of synthetic tabular data](https://images.openai.com/static-rsc-4/TFw1Z9KZGlgzdpyOiSK6YOpaUTpyGEFKqvOVUVQ-w6dZgz2WVuzjj-4robNI506YAt1An7Ygh6aFrlZ_AIwD3gcnDaG62sHP4eBU2vEN9huYF8Rx7PxUCE5DEPs-UjD91phsdixYhdMwAwTaWwtlUNet-TRWIZWtjXki-nsEB0E?purpose=inline)

[Evaluation Report — NVIDIA NeMo Microservices](https://images.openai.com/static-rsc-4/tj4e3MtskZuZ6aNzHlemjMYvQWWfV8MFCLntOrofCT2jzGbRsrP5X22zilsBBR_fF2BaE1yzxwKCoRYwa5ab-4JcUq_9CZS1CRdAdn87_gfZaJAKGB7kv58IAKYnhUu6jzDtbAJxEy6PNj8TMugja07-r9gZfoT3-URNNLR7GgE?purpose=inline)

[#syntheticdata #development #data #datademocratization | YData (acquired by KPMG)](https://images.openai.com/static-rsc-4/9zbcqNqyFBPb_2IwPLuBm9h5Yvt61ffUV1ssvIiwpA3GuWvcBLSsYe3JCBdX9FbudIdUIEGf2XcfIQtzsZvuA50YkbIsB1Ml0e-EhSGSXdPGHSDw_Ci0Jh9WPc8dAcmBXA-zVPlVYmkbDxuxWfmS06kqgpTIwLiD4YBSpXFo1xM?purpose=inline)

[Revolutionizing Data Privacy: Generate Synthetic Databases with Gretel Relational | by Moez Ali | Medium](https://images.openai.com/static-rsc-4/rv2iq_YgSVUqGFUOXtqRBEaXHoBIeXPKMl2U4qHy7ydf05egKmfFwVumhHVpQzv8okxMLciKDyDdf_K6DuPI_3eluH5g-o0tda-x_vpaIxfgEJ8nOkYblHWou9S0CLSD4syadJjKL-D4CTrKlEnX7l6ccL8zkRF3vJhkfORV_Oo?purpose=inline)

[Medium](https://images.openai.com/static-rsc-4/xV-9Si7KpqcdUtEWjJPjv0AuPAoaJUsoC1KKlGfOgxNuBj5NWPDLsPEaRMWizf0ngs3qzmbj-rtn6CGLz3MPKhsKjfq0PENRAZD4HNXbRIyRPGJJhmMC-nXEmrAvMC5uayte2YhF1KXtfilVFy1MvPuQuKc1Bu94BhJtV1pOFjg?purpose=inline)

[Really Useful Synthetic Data -- A Framework to Evaluate the Quality of Differentially Private Synthetic Data | Dr. Marcel Neunhoeffer](https://images.openai.com/static-rsc-4/264CgDSgzFN6pmfTV7t03-_z5Kh5Tqaj77pU4rv1BRoKyZh-Pa8tuW_fFp1m5RaFlj11qsXtun4HEeCOcmfnRHUZDJkwfIkx_OdDOKnQRcSlsNAt2SA1w_AmyszgoIyQrLD4PvISYHahvr-Qs864dfECRm0jRRhicTUoIeRmKpA?purpose=inline)


### Core capabilities

1. Schema-aware generation.
2. Relational consistency.
3. Statistical fidelity.
4. Temporal pattern preservation.
5. Privacy-risk assessment.

Data Mirage should consume Schema Archaeologist's output.

For example, it discovers:

- Customers have one-to-many relationships with orders.
- Orders have one-to-many relationships with order items.
- Transactions have timestamps and amounts.
- Certain columns have skewed distributions.

Data Mirage uses this information to generate a consistent synthetic dataset.

Use SDV as a baseline rather than implementing every statistical generation algorithm yourself. Its ecosystem supports single-table, relational, and sequential synthetic data generation and evaluation.

### MVP

- Relational generation across three tables.
- Statistical comparison.
- Referential integrity checks.
- Export to Parquet and PostgreSQL.

### Important limitation

Passing statistical similarity tests does not prove a dataset is anonymous or privacy-safe. Treat privacy risk as a separate, explicitly bounded evaluation.

### Useful baselines

| Product / repository | What to study |
|---|---|
| [SDV](https://github.com/sdv-dev/SDV) | Synthetic data generation and evaluation |
| [Faker](https://github.com/joke2k/faker) | Basic deterministic data generation |
| [Great Expectations](https://github.com/great-expectations/great_expectations) | Data quality expectations and validation |
| [YData Synthetic](https://github.com/ydataai/ydata-synthetic) | Synthetic data evaluation concepts |

## 4.3 ContractBreaker — Data and API validation

**Core capability:** Discover violations and defects that ordinary tests miss.

Suggested visual references:

- [Schemathesis](https://github.com/schemathesis/schemathesis)
- [Hypothesis](https://github.com/HypothesisWorks/hypothesis)
- [Great Expectations](https://github.com/great-expectations/great_expectations)

[Schema Coverage - Schemathesis](https://images.openai.com/static-rsc-4/FaHeNPB0N64TRs4zVyvZ63xZQdkyowEiCZb_Wz4fmpDX-wZAME32LOydoZSXuNdf4KMXyKcrhDPal3YeM3OcgQHl02nLlo7zLoYSHT327rAz99Qqz1n4DSvOCsmpI7GEzQCVttYgJ8xvyrt-d0VGkglsRIQTwX0uiDZkEEeQkqc?purpose=inline)

[Generate API tests with Katalon Studio's AI | Katalon Docs](https://images.openai.com/static-rsc-4/yR7ud_GFGGkpAjDBdbbVZqnURzQo5gMLfARG2wqqy7HTeRikqQm-znxu24BinaRBU3CYkZWZZxkGF801vtvsr3DU3WhWk82Vlq5LrNW-eBDANJt01qqScxf54npPkobzLVA6GGYvVce-bM1WkWbprsOcSD0FCawfb8wg9ImuyG0?purpose=inline)

[Analysis of Vulnerabilities in College Web-Based System | MDPI](https://images.openai.com/static-rsc-4/PvBVqPoNVIcisrB2t9q3kWH0eAkHd0zVGlnKJFWjsddAdABzwAB3ULzDgpNw2ptyxydycSNIretNoQmRcefB_O8mK9AHKtZhJCljztt7jXjl6zbObokR4GAlLF9Ap18aHsfldT--GgZel1wVqEr6UqSnEPM6bz7YJMWyky59q7k?purpose=inline)

[How to use test data in Apidog? - Apidog Docs](https://images.openai.com/static-rsc-4/ZJivY3pPW0_swFqdZX1G_MWsGopKGikKzIY5vHY_rSeAFeSaqgV0G6XUvYg1xDVqFMSFIljgtCpnTsVucjJJ6-pPPN0NrdNPPAs4WcS9hIFpvGwGC19A8uks91FfEaSFC7O4fxWPlPyqq6-BcN9o8SlJEsFpFf60X-Or8S3n8ZI?purpose=inline)

[Different levels of API contract testing with Microcks | by Laurent Broudoux | Medium](https://images.openai.com/static-rsc-4/g-r1kWZokjxBORK3wRJ-fIBiwEN-Q7UNKKnzKKCw--AcsUxj7eDZxw4anGRL3-cnHk75Q6K4SUmVpkfWw4pq8QpYXwRNCsaWDsHo3_qyIhKfeszD0HASIesCKznBMCw-RJ8B3OKBa5FyHOS-9TvQDdPOfQ2F5onJx97Z0xWnT_c?purpose=inline)

[Schema Coverage - Schemathesis](https://images.openai.com/static-rsc-4/KyMm2DyTVQvp9gv5bTEzhF_Xw0m0vlAwgOfdaOujHGG4cGtcWebkzpgOO_M86jgIX63SQK1nNBIDJNBFD3W5G9UbhD7IvsC660zzKMlX9S4vehOZNxEJFzyOMUrRzaZ3c3BxzQXPrrqjaMEyHmRjJs-jEJ4Btm4eNcEjH4YhkgY?purpose=inline)

[VisCom - Universität Ulm](https://images.openai.com/static-rsc-4/pvBQHRTyOSsmG-IylhBAAmFJAWYFB3mb78TAP443WqRVLWwSfRYWI6sko0HuypyvIN9alNQ6QwTOwpkKbORfnOC1m8MscuqsLelb5THZatfNWj_GhvGuxEJebnS7gYbw0-ghwYZmWYqZ7Wgs-oBGm64Fi2xvlM7ZAfVEEtq7IFk?purpose=inline)

[Automatic post-fuzzing triage and automation using esReven](https://images.openai.com/static-rsc-4/QpWo2Gh2k7pV40tIxDoonShXMZaZ6KeZqTqDOP9Vhnyv3vebSsJ3EhNaViDQv1eyA8jc2SLqhLR7l5JBeYSYj_tXHL7DWpKAn6psYyAH1q0rxB5b00ZLereTtVs8LTXKmTZvY6upv2gtX6JombhivW5t_-zJ-jkPSdLPCEwoqo8?purpose=inline)

[Generate API tests with Katalon Studio's AI (beta) | Katalon Docs](https://images.openai.com/static-rsc-4/Gg61b0q2YB7uft8U4TfGJZgB-Nvqwqf1Kllr9v7OHKFBuJlXdF-tSIDvdbEQkUM3zSE-uQ3b12_5YikOT-F10PzR7Hlg3Hw9x77I-GGopySsmsGuUAjyREjj6T57XaKr3lAEe-fT8gzo7-P8JuszeswX13MLa3qZNw6pyTySgi8?purpose=inline)

[Operation Pact or: How I Learned to Stop Worrying and Love Contract Testing - DEV Community](https://images.openai.com/static-rsc-4/1b2iw0zPZTb4eCclwWaoNYd_BnYbSR38mfGPWJ81MgxalcUGs0ozy_ZzxIXjzCaDs5HoWQhqiDGlrlso6c4P5Pj88x4np_fj0MxCb1Dub8jKm7WJQ-0ZCjQh_9-jTMZ30AywyP_4aWBMH4W8eBwfwCFUeOGby2I1yq38L_b9dhg?purpose=inline)

[How I write 1000s tests with little effort - by Daniel Moka](https://images.openai.com/static-rsc-4/z9OIXEa_TtQrCu0NzstWv1AndStRXqx3idTu3rlWq6CA2h4gdHjZDv_1YOyAhFB92TFK5xnckha-6-UQhwvDkyzXGp0eIMpLg9Od3dxjg7JeZlmZMaq7jgcHjeDKBKFnXV_VPA4a9dv2SrS23e6QsYKSe5eQXbDSuRt7njQpRss?purpose=inline)

[IEEE VIS 2023 Content: FuzzPlanner: Visually Assisting the Design of Firmware Fuzzing Campaigns](https://images.openai.com/static-rsc-4/1RiB7l8OvhLzG3EUImuljQdYSiLAn2CSLa1l8fBwLFClrkknqMOPHRjxxvVbuJjWkfn6iTQ1cJuiAhO8eY5C5IRP2ZlZQQHR7wT-3QxHWeJMaR26q-7I_qAZW_x1fLXqIbZX5Ngth0hgobsTwcBFOc9JUEl5wj9WUou-pLSImuY?purpose=inline)

[Contract Testing | Specmatic](https://images.openai.com/static-rsc-4/yW6afvFVzzM1j4Zu9qATuyIhu3ktEHldN1z5YTvQ0_szbetrKrv2B5sC6Y7jH9c3QiNt9DcO3bmyxcngGjtksHqYMmcvUNRCntzzRejnKQpSO4bUABk00IJqJ7GbGWRezhwyS1Grk25xN9N7Ibcu1YrJcUtC8BkzIJ_5uWXbZd4?purpose=inline)

[5 Minutes. 4000+ API Test Cases. Zero Human Involvement](https://images.openai.com/static-rsc-4/lRHC9k_Tca9O7gq-SIhQK5vQErJ-X0Dip9HURhySejnc5EY3YsMbaBycxnu8AuBI2pHQg_DveiTv4A4g58Hn7m2FnXUGwBKNttjhslwPoZTWUS72tgWPYt3JpCPL0veEw0RWWkpbaZw6e0Jzod1HTGK1dISOatGNqi_7yc18bOY?purpose=inline)


Split this into two test domains:

| Domain | Examples |
|---|---|
| API contracts | OpenAPI schema violations, invalid responses, stateful failures |
| Data contracts | Nullability, uniqueness, schema drift, referential integrity, distribution changes |

Do not create a second implementation of a generic property-based testing engine.

Use Hypothesis and Schemathesis as the testing foundation. Schemathesis supports stateful testing, adaptive generation, and shrinking failing requests into minimal reproductions.

### Differentiating features

- AI-assisted generation of domain-specific test hypotheses.
- Cross-layer testing of APIs and data pipelines.
- Automatically linking violations to discovered schemas.
- Intelligent prioritization of uncovered contracts.
- Evidence-backed defect classification.

### MVP

- REST/OpenAPI testing.
- Database data contracts.
- Deterministic mutation strategies.
- Failure minimization.
- Reproducible reports.

### Defer

A replacement for pytest, Hypothesis, or Schemathesis.

### Useful baselines

| Product / repository | What to study |
|---|---|
| [Schemathesis](https://github.com/schemathesis/schemathesis) | API fuzzing and failure minimization |
| [Hypothesis](https://github.com/HypothesisWorks/hypothesis) | Generative testing and shrinking |
| [Great Expectations](https://github.com/great-expectations/great_expectations) | Data contracts and validation |
| [Soda Core](https://github.com/sodadata/soda-core) | Data quality checks |
| [dbt Core](https://github.com/dbt-labs/dbt-core) | Transformation testing and model contracts |

## 4.4 Intent Compiler — Reliable AI execution

**Core capability:** Translate operational intent into validated and executable workflows.

Suggested visual references:

- [PydanticAI](https://github.com/pydantic/pydantic-ai)
- [LangGraph](https://github.com/langchain-ai/langgraph)
- [Temporal](https://github.com/temporalio/temporal)

[Visual Notebooks in Visual Notebooks | C3 AI Documentation](https://images.openai.com/static-rsc-4/oC3RsXcGXS3PqRftUijIvrC2Y-XOLelbFxTSP-Z8c2Pl2qQSL-lFaESlLeKZPtiP4XlviLeZC45rVU3NsGbN09GKnelTE_t8deMnmbZEc7ITW9jRoUkX0F7tS3SqACpThHUmavDflRrJDz9IUWVol7gUzTJ2UN8ozla81EK5hms?purpose=inline)

[L11: Compilers](https://images.openai.com/static-rsc-4/fq6E9EZzMjY_-qgtgIEY5rGAE3eoL-uPsNlck1By4tvy9PZ7A-r6kDFtsg5nf2Su_wV7IrKpIdIVdUYTolZ2pRLW7IJ5xS_JAHY_6BxjtjcRxIvBhCOe5tbwwL15t2QLgcJF9Hgp6VvL85z07QK6j6i0saFHLlcOrtRwMsGaj7c?purpose=inline)

[UI Overview — Airflow 3.0.2 Documentation](https://images.openai.com/static-rsc-4/CD5Hg8856LsHs0LDJPUeO-oVI6TKMvbNUbbkyWcspJrvO38pIAfDssNEIjgijMwa6xO_VwW2eI6rg8ppPrPC9nqn9oae5-knsrIdB1XAmuR-zmPcZywSvF_BpqHkDFZpWaUbUn83C1qtrUDVV-c1pX6L7XOlTXDoWHDcvT8E8Cw?purpose=inline)

[Apache Iceberg - Periodical report example with Nussknacker | by The Nussknacker Blog | Medium](https://images.openai.com/static-rsc-4/0D-noWANicssz-7RZoOofs0niskXfOGygmWYctPehJVOxJ8kuspb2x3as4p-rG9bsH-kfuTMaEj6h3FGbhxHG_tThNL_1k7jNIsQ6wmdU_Q1zh8DGYZcH3yTU7FdtIEDuVuLWPuj9TMCnf8d-J1-TYK-vL-db1KbAOAo_DTxn7o?purpose=inline)

[Web UI | Dagu](https://images.openai.com/static-rsc-4/XKrhzMwrEp5T9vO918LAYNTvGWr1vPIL6k9xXXN8dsCmcjyR2pdLpzR8hk6d3cHlvkInuXH-7ilNPQDQMDDPOjKgIl0BnY-nQgVqjGgRww-BKX0Xwcid63SefvGfnhjtGmo766HSxuBbsusde59UJGlVgUjYkensYAcVQGs6nYc?purpose=inline)

[Hamilton UI: Streamlining Metadata, Tracking, Lineage/Tracing, and Observability for Your Dataflows](https://images.openai.com/static-rsc-4/R1QZH4wbl3n9TWf0qARIzdrZYY1si6CrowKQdKCvJuTiEubv2TFYwjAunQrdmvsiV11Y24LrVDA404ZlG2ugbTa6JRjtqISrVebwQ9vDNnhDRsPTAyTwwEj-D9h4pYJe46foSAlWOCLMF_-aFKmKWOp5-iou1oXJH45AIv5AlXw?purpose=inline)

[If-then-else in LLVM Control Flow](https://images.openai.com/static-rsc-4/ECxsTRWCxz3LrkPE1fiLfzTfL7_gyNNZlDgdemWLLPOGj-jTzY4u1_N-Jj8VTF1zvYpkJBhJgMPCa3RGv3oUrERpbegor_7szLSVemGeLPkIVUNMqIGbn8DU5n79BhpcJbLa2V6XfgMKTzaGRBVPjpwI4olAEDUQFJB4-srls1Y?purpose=inline)

[Argo Workflow Templates](https://images.openai.com/static-rsc-4/ACWsSrM4S1tYrv_ZeZrh_WkQaO_uy_2Z5M7epv-J2U7e3DobpyJ6YWLVnjFqGz2O_WzvLnnqOO3FAhedkpRi0N_hAIqciOSIGEfDBG5_hRy-nY-E5BYpOV6J7wSt5BZUR1J87DOGnPTH4rAuKYadBm5xq-mmik4sjW_B4V6utxE?purpose=inline)

[CloverDX 7.0  | CloverDX Customer Portal](https://images.openai.com/static-rsc-4/SWfXG0s5ee7OsHa5QyIa5AqNsGsDxqVfjNwvTi0Vt-vyWZQ5z6eCcyxELxHDIS4soM4MvoD85BZVdfRPQEhEnyEHXcQstd5ADDTXp3LVZl8oxIqodcV6PIqCrR7KFD7mSLV9bluuTalLUrNYNDCva7qWErYk9LtWvPEUCVEJshs?purpose=inline)

[Running a workflow locally — Flyte](https://images.openai.com/static-rsc-4/ip748vepSHiNAcOL6-AcDgPxddr4gCMiVpyQG3mtw6V9RtEBNokM6cC5oRi37fkzwiTzYJJcwh-kpaUmtdsGobQmqTcTe3BJwImcP8lCzUCIQZWTxxOppx7KbS5WikYGeZywjYE_TJHXsPR1XvPnci36tAhKR9CLyWuSLk7E2bk?purpose=inline)

[PPT - CPSC 325 - Compiler PowerPoint Presentation, free download - ID:4382348](https://images.openai.com/static-rsc-4/8bDwfs4-1mKUohWh3srAMwHSWwdm1XiWK3zRALGFA0jPGuaS5s46eKUWN4heKEIxvgF-HBBRMt4FzfX5OD0jGzHOLdY-yw3qoYO3wG98VxjrnKoS6aaA4ENIh6nSWPHEDCrF_ibF5pDYtWWHY9nmSVlb3dOF5H_74tmSGe2BV4g?purpose=inline)

[GitHub - xuhongxu96/editflow: DAG workflow editor · GitHub](https://images.openai.com/static-rsc-4/DDcJFJ6KmfYdesB0C6O2xaUiZAX3LSpVOo_bugngHSKWjbzunFhlnOsep7RwJo_YXJcnIIopr2n0bDGyVnOahVzaNRUq8dXM430UoGBJ0Ib4Fn2Po5TGr1rxHlu3JC0UKdsEbkvP5sgi2p57HgC1T0nfHf4vA7_EssHQVysIA00?purpose=inline)

[dagman module - github.com/yohamta/dagman - Go Packages](https://images.openai.com/static-rsc-4/L1p-mm0NbEcHVQmsvrcsebk-1LSMcKdxvu98Iglb4QNl8H--MXUClEoHxFBVHjsxgRTkx48fQa8AFJd-Hig5X5CYS9tQhGXNz3VJc0JFq3qBojj879cLAQUdcO_o-3DX9Mq95wogHQqBmJvuKcEpoeZqPGFWFTp7c_dms8aFX0Q?purpose=inline)


Example user request:

> Identify customers with overdue invoices, group them by region, calculate outstanding balances, validate the results, and export a report.

The system should produce:

1. Parsed intent.
2. Typed intermediate representation.
3. Semantic validation.
4. Permission validation.
5. Execution plan.
6. Human approval where necessary.
7. Deterministic execution.
8. Execution report.

The LLM should never directly execute arbitrary SQL or Python. Instead, it should produce a constrained workflow representation, which your compiler validates before execution.

### MVP

- 10–15 typed operations.
- A small workflow DSL.
- IR validation.
- Deterministic execution.
- Execution visualization.
- Human approval.

### Defer

An unrestricted autonomous agent or a general-purpose natural-language programming language.

### Useful baselines

| Product / repository | What to study |
|---|---|
| [PydanticAI](https://github.com/pydantic/pydantic-ai) | Typed AI outputs and dependency injection |
| [LangGraph](https://github.com/langchain-ai/langgraph) | State machines and workflow control |
| [Temporal](https://github.com/temporalio/temporal) | Durable execution and retries |
| [Prefect](https://github.com/PrefectHQ/prefect) | Workflow execution and observability |
| [LiteLLM](https://github.com/BerriAI/litellm) | Model adapters and provider abstraction |

Use PydanticAI or a lightweight custom adapter for the initial compiler. You do not need LangGraph simply because the application involves AI. Introduce graph-based agent orchestration only if the workflow genuinely requires dynamic agent state and branching.

## 4.5 Pipeline Autopsy — Data operations and reliability

**Core capability:** Understand why data pipelines fail and what should happen next.

Suggested visual references:

- [Dagster](https://github.com/dagster-io/dagster)
- [OpenLineage](https://github.com/OpenLineage/OpenLineage)
- [Marquez](https://github.com/MarquezProject/marquez)
- [OpenTelemetry](https://github.com/open-telemetry/opentelemetry-python)

[Ensure trust across the entire data life cycle with Datadog Data Observability | Datadog](https://images.openai.com/static-rsc-4/aDZJFiiBrnC1izmjq73LdbpXc3z23hCyi5q6lYH2ha6AgX5rbmkbxTXWtrecd_obY8Z4ANtJWMTMFcinoHM0izF9Rp59e37des55K1ISeFilGSi3WPX7kkc2LVTx7MpUtcap3XAPwMju8VHI7Tw972g7_rfG0_-nOkr1Tr_msrA?purpose=inline)

[Asset selection examples | Dagster Docs](https://images.openai.com/static-rsc-4/x6WtaBRSh5Pg80r4U5Nsb8TPf-rVi8anlgeCRwrVghVCw4sTgSo0SMlWPOkSIIOdrcHdoEtmiMEF2VgjX05sqsIx1kxlkWmpAxs84dqwxUfO7gLUa8GiFLBldYW-Ng2pb_8SUM5884eeIIt7ikj85HuOfNhZmdBxZRY3wM7o8og?purpose=inline)

[A Redesign of Metaplane's Incidents | Metaplane](https://images.openai.com/static-rsc-4/XjBKj6jnSxRax390vTJ8CNcrl2mF4GY2wNfiebMKAwLseOAnWxIVF9DiZNC8t4mGTLoOQoaHlpxjrWV4_nwr2Jb72I3NXwBnxTeQBw0V7Lo9N49yILCD9Afx0KhQln9te3cY87SHvoLq6v29WsrtWBBpOHVl0sJE0cnMq3B8Vw0?purpose=inline)

[Databand - DBMS Tools](https://images.openai.com/static-rsc-4/IqaZD7ckNTTqKgriK3lASDeqjAetFJcK55_JZzcGuRgIoFng811Je0ia5YYQnndnLwb_tM6-hytKE8zEwgn-ulGWHQcVsa-dzF5PSIzjd2XTmM_GdiGjirO8q7sJ1zsDL3FV4Z23dN3ZLIFs-y7i1L2LpnB1TBjiIjsjxUuuC34?purpose=inline)

[Asset checks | Dagster Docs](https://images.openai.com/static-rsc-4/D73bCLL1kZEHRfZiLJRH8Ya7onGLczIauNBZhvaGQD4rGvwxcFyUirI_P3WIoP_gXSaEcbTWNhwcJ1ONpqjn3HexLDHcrjIHqkxEupBivQeKNMJLlvg7mr2LAe4vTIwY9RmECkOrp6QqASaG8VT5rk7Zca4EaOj-YxjUSuEmuVQ?purpose=inline)

[Data Lineage for Data Observability and Impact Analysis | Sifflet](https://images.openai.com/static-rsc-4/Zc1ZxmMPdXkj1OOEWNxLn7ffDpwQCql3Sbd9GwZxejztFIIFPX4j8y2ghnVoCyTFZjaH3tqMaj6HEBVCWQCj8m741ZolC6juLg9VMYu-Cze1Ti_QxWw1FO8wwCoDuJ9Depw_fl6KeSoqPvwMgSXDuQBdtNu0lbFab0Obrbnyrvs?purpose=inline)

[Snowflake Tutorial: Data Quality and Anomaly Testing Framework | Orchestra](https://images.openai.com/static-rsc-4/ZJKJEQAv2KQWiUSjMQqqchn36QVzggeGgbVkO8FDSclO11rlzOGbW-t9a0C_kaDxnyKI8Z4bvPSCRj4vP5jKEBE2fNAqMzVsE9RE0xXAdEDW9Ofc0o8DGFGalOham-FnslDjMVuQwX6bcQTM3UFrpy_nXpSVMuSd837mBikYUJE?purpose=inline)

[Monte Carlo Incident IQ looks to improve data observability | TechTarget](https://images.openai.com/static-rsc-4/mutVO3ROpbN3ozQ26y4FUN1FT1wh5H-ymKcTMEAJ6iMLPYHeg4jb-0rp3XLg_teJDQ6EEuGpo-0oxvH40n5jP9U1mD1LyVwDc3vduyFFl0FT-xwnnOhAcscCao5RI88Bn-pJNcezUGncG0svlp2FLEr1XotrIJTKB4YX97XBmeA?purpose=inline)

[OpenLineage as the Spine of Data Observability](https://images.openai.com/static-rsc-4/uCQH9a7S4NOZlRRJUK2PK5H6wEHgWH0kcZSDXjIpf4w5abQiGzromCx4Ad0ZqnTgvnfMqIho5py-FvX_DzinUzl5Q9OmAfzDVkV49XvDZBRTx6lexpzGglGeXOLMuikbl_cxae25mYyihS2-fU21NYyKLzeWs6_94x2jITHeKrg?purpose=inline)

[Watchdog | Datadog](https://images.openai.com/static-rsc-4/6uTXQKKhlg0FPIimmxNdadDsTsakxDlCmSJtJauygi5WZwsBEx6s_Zk5bxJuVRkz-js_tIY2dxujCALYB-dbXRjjbjqs0H9BoMgOhrToUyga2nC-m29GblJ0r_pKq_C0yd1JjQqfs4ykjklHznkBlkSfgeG1UXFvx93zUfVbM1s?purpose=inline)

[How Databand Achieves Automated Data Lineage | Databand | Databand, an IBM Company](https://images.openai.com/static-rsc-4/QwSWaiAbRTLrlUfwo4e18b3Kd1TSzzecLQpevfQwKokQjVPxG9ioARvEQhsvlP_e_Dqm2k00_RYuIrhXyL-V1E2gW40agyrDYZgMpqiBkAXnH_9INk1LM4nmB9xvN081o_0OWeV3usQQ4d0hegdc1wYmyYoixl9-yeo1hKJhjXk?purpose=inline)

[Lesson 5: Creating assets that depend on dbt models](https://images.openai.com/static-rsc-4/99iuX8IOZVbmBaSdOdkmUYT2jw6eda2dq9XZUR4IbXHVEe_0Ge1ieOs_CDurrL1gQh41_YbiOWpWdd8w30AsD7fuutfUW0axcoNEQCve7xu7BwmkBE4cEXkaUSyl6qJlLbHS9SvqhpHktrgC8XphLIc3LhNkD1chYMyCCGKhJz4?purpose=inline)

[Quality Monitoring | Data Observability | Datadog](https://images.openai.com/static-rsc-4/wi6I83jQ2FIZSKajRglH2XYdqSwLLJLJRdF9Qv3Ikladx9DcQGgOkTBkeXtbZ21a396iO5yfanA4IA7YU8Ytc4A9nP82Bh5bORM64dwO7UU5QNSGsiKL5-zp3wERfUl27wdvPdBImGQ2U_OLGUTErqedyQwQ8Q3LfBs3CYxVnx4?purpose=inline)


### Core capabilities

- Pipeline event ingestion.
- Execution and dependency reconstruction.
- Anomaly detection.
- Failure propagation analysis.
- Root-cause candidate ranking.
- Recovery planning.
- Recovery verification.

Its most important feature should be an evidence-backed investigation.

Example:

A downstream reporting table is missing records.

The system traces backwards:

- Reporting table failed its volume check.
- Its upstream transformation completed successfully.
- Its staging table has an unusual drop in incoming records.
- The ingestion job processed fewer files than expected.
- The source file arrival schedule was delayed.

The system should identify the ingestion stage as the leading root-cause candidate, not simply blame the reporting table.

### MVP

- A simulated pipeline.
- Event ingestion.
- Lineage reconstruction.
- 10 predefined failure scenarios.
- Root-cause ranking.
- Verified recovery recommendations.

### Defer

A replacement for Datadog, Monte Carlo, or a production orchestration engine.

### Useful baselines

| Product / repository | What to study |
|---|---|
| [Dagster](https://github.com/dagster-io/dagster) | Data assets and execution metadata |
| [OpenLineage](https://github.com/OpenLineage/OpenLineage) | Lineage event standards |
| [Marquez](https://github.com/MarquezProject/marquez) | Lineage visualization |
| [OpenTelemetry Python](https://github.com/open-telemetry/opentelemetry-python) | Traces, metrics, and logs |
| [Elementary](https://github.com/elementary-data/elementary) | Data anomaly and incident workflows |

OpenLineage is valuable because it provides a shared event vocabulary instead of forcing you to invent a proprietary pipeline lineage format.

---

# 5. Existing products and repositories

Do not measure your work exclusively against other portfolio projects. Study mature open-source systems and commercial products to understand the problems production engineers need to solve.

Organize research into three categories:

- **North stars:** How mature products structure their capabilities.
- **Implementation baselines:** Existing open-source components to integrate.
- **Differentiation opportunities:** What your system contributes beyond those tools.

The repositories listed in Section 4 are the primary starting points. A few broader commercial and ecosystem references are also useful:

| Product | Relevant area | What to learn |
|---|---|---|
| [Monte Carlo](https://www.montecarlodata.com/) | Data observability | Incident workflows and data reliability |
| [Datadog](https://www.datadoghq.com/) | Observability | Investigation UX, telemetry, alerting |
| [Great Expectations](https://greatexpectations.io/) | Data quality | Expectation-based validation |
| [Soda](https://www.soda.io/) | Data quality | Data quality checks and monitoring |
| [DataHub](https://datahubproject.io/) | Metadata | Metadata graph and discovery |
| [OpenMetadata](https://open-metadata.org/) | Metadata | Catalog, governance, lineage |
| [Dagster](https://dagster.io/) | Orchestration | Asset-centric orchestration |
| [Temporal](https://temporal.io/) | Durable execution | Retries, state, recovery |

The goal is not to clone these products. Use them to understand mature design choices, then choose a narrow problem where your integrated workflow provides a differentiated experience.

---

# 6. AI development tools and skills

Given the preference for Claude Code inside VS Code, keep that as the primary development environment, but build a reusable AI development harness for the entire platform.

There are two distinct categories of AI tooling:

1. Tools that help build the platform.
2. Tools that become part of the platform itself.

Do not confuse the two.

## 6.1 Tools for building the platform

| Tool | Recommended use | Resource |
|---|---|---|
| Claude Code | Primary coding agent, architecture exploration, implementation, testing, review | [Documentation](https://code.claude.com/docs) |
| Ollama | Local model experimentation, structured-output testing, offline inference | [Website](https://ollama.com/) |
| Aider | Git-aware editing and focused changes | [GitHub](https://github.com/Aider-AI/aider) |
| Continue | VS Code integration and local model experimentation | [GitHub](https://github.com/continuedev/continue) |
| GitHub Copilot | Optional autocomplete and quick assistance; verify free-tier limits | [Website](https://github.com/features/copilot) |

Suggested setup:

- Claude Code for substantial engineering tasks.
- Ollama for local inference experimentation.
- Aider or Continue as optional alternatives, not additional mandatory tools.
- GitHub Actions for independent verification of AI-generated code.

Do not waste time trying to operate several coding agents simultaneously. One well-configured agent with strong repository context is more valuable than five agents with conflicting instructions.

## 6.2 AI development skills to create

Create a reusable `.claude/skills/` library.

| Skill | Purpose |
|---|---|
| `architecture-design` | Design modules, boundaries, and dependencies |
| `adr-authoring` | Document and evaluate architectural decisions |
| `database-design` | Design schemas, indexes, and migrations |
| `python-engineering` | Enforce Python coding standards |
| `api-design` | Design REST APIs and contracts |
| `test-engineering` | Create unit, integration, and property-based tests |
| `data-engineering` | Apply ETL, data modeling, and quality principles |
| `ai-engineering` | Implement structured outputs, model adapters, and evaluations |
| `security-review` | Review permissions, injection, isolation, and secrets |
| `performance-review` | Identify bottlenecks and benchmark performance |
| `code-review` | Review maintainability, correctness, and architecture |
| `documentation` | Produce technical documentation |
| `release-engineering` | Prepare releases, changelogs, and deployment checks |

Create specialized subagents:

- **Architect:** Read-only architectural analysis and design reviews.
- **Backend Engineer:** Python implementation and API design.
- **Data Engineer:** SQL, schema, pipeline, and data quality implementation.
- **AI Engineer:** Model integration and evaluation.
- **QA Engineer:** Test generation, failure analysis, and regression testing.
- **Security Reviewer:** Threat modeling and security audits.

Subagents should have restricted responsibilities. For example, the Architect should not independently rewrite implementation code.

## 6.3 Claude Code configuration

Use these extension points:

| Feature | How to use it |
|---|---|
| `CLAUDE.md` | Permanent project context and engineering rules |
| Skills | Reusable procedures and specialized knowledge |
| Hooks | Automatic formatting, linting, and quality checks |
| Subagents | Isolated research and independent reviews |
| MCP | Connections to GitHub, databases, and documentation |
| Plugins | Package reusable development capabilities |

Prioritize skills, hooks, and subagents before adding many MCP integrations.

Official references:

- [Skills](https://code.claude.com/docs/en/skills)
- [Hooks](https://code.claude.com/docs/en/hooks-guide)
- [Subagents](https://code.claude.com/docs/en/sub-agents)
- [MCP](https://code.claude.com/docs/en/mcp)
- [Plugins](https://code.claude.com/docs/en/plugins)
- [Project memory](https://code.claude.com/docs/en/memory)

Hooks are useful for enforcing deterministic actions, while skills provide reusable expertise.

## 6.4 MCP servers and integrations

| Integration | What it enables | Priority |
|---|---|---|
| GitHub MCP | Issues, PRs, repository information | High |
| PostgreSQL MCP | Inspect and query development databases | High |
| Filesystem MCP | Controlled project file access | Medium |
| Context7 MCP | Retrieve current library documentation | High |
| Playwright MCP | Browser testing and UI investigation | Medium |
| Docker MCP | Container inspection and management | Medium |

Repositories:

- [GitHub MCP Server](https://github.com/github/github-mcp-server)
- [PostgreSQL MCP Server](https://github.com/crystaldba/postgres-mcp)
- [Context7](https://github.com/upstash/context7)
- [Playwright MCP](https://github.com/microsoft/playwright-mcp)

Security recommendation: give the AI development environment read-only database access by default. Use a separate development database and require explicit approval for destructive operations, migrations, or external actions.

---

# 7. Shared evaluation and observability

Evaluation should be a core platform capability, not an afterthought.

Every evaluation should have:

- A versioned test dataset.
- A defined expected outcome.
- A repeatable execution procedure.
- A measurable success criterion.
- Recorded model and configuration versions.
- Execution latency.
- Resource utilization.
- Failure classification.

For AI-dependent operations, capture:

- Input.
- Expected structured output.
- Actual structured output.
- Validation result.
- Model identifier.
- Inference duration.
- Retry count.
- Token usage where available.
- Human approval or correction.

## 7.1 Evaluation metrics by module

| Module | Core evaluation metrics |
|---|---|
| Schema Archaeologist | Relationship precision/recall, semantic classification accuracy, profiling accuracy |
| Data Mirage | Statistical fidelity, correlation preservation, relational consistency, privacy-risk measurements |
| ContractBreaker | Defect detection rate, false-positive rate, mutation coverage, failure minimization ratio |
| Intent Compiler | IR validity, semantic accuracy, execution correctness, unauthorized-action rejection |
| Pipeline Autopsy | Root-cause top-1/top-3 accuracy, evidence coverage, false-positive rate, recovery success |

## 7.2 Example evaluation dashboard

The following values are illustrative only, not actual benchmark results.

| Metric | Example result |
|---|---:|
| Intent IR validity | 96% |
| Root-cause top-1 accuracy | 82% |
| Contract defect detection | 91% |
| Relational integrity | 99.9% |

Example model comparison:

| Model | Valid outputs | Median latency |
|---|---:|---:|
| Model A | 96% | 2.4 s |
| Model B | 91% | 1.3 s |
| Deterministic baseline | 100%* | 0.02 s |

\*For the subset of tasks expressible through deterministic rules.

Useful tools:

- [Langfuse](https://github.com/langfuse/langfuse) — LLM tracing and evaluation.
- [Promptfoo](https://github.com/promptfoo/promptfoo) — Model and prompt evaluations.
- [DeepEval](https://github.com/confident-ai/deepeval) — LLM evaluation framework.
- [OpenTelemetry](https://github.com/open-telemetry/opentelemetry-python) — Application observability.
- [MLflow](https://github.com/mlflow/mlflow) — Experiment tracking and model lifecycle management.

Initially choose OpenTelemetry plus a lightweight custom evaluation harness. Add Langfuse if a richer LLM observability interface is needed. There is no need to adopt all five tools.

---

# 8. Repository structure

Use a **monorepo**.

There is one platform, shared domain models, shared infrastructure, and five tightly related applications. A monorepo makes architectural consistency and cross-module changes easier.

```text
datafoundry/
│
├── CLAUDE.md
├── README.md
├── CONTRIBUTING.md
├── SECURITY.md
├── LICENSE
├── pyproject.toml
├── poetry.lock
├── .python-version
├── .env.example
├── .gitignore
│
├── .claude/
│   ├── settings.json
│   ├── agents/
│   │   ├── architect.md
│   │   ├── backend-engineer.md
│   │   ├── data-engineer.md
│   │   ├── ai-engineer.md
│   │   ├── qa-engineer.md
│   │   └── security-reviewer.md
│   └── skills/
│       ├── architecture-design/
│       │   └── SKILL.md
│       ├── python-engineering/
│       │   └── SKILL.md
│       ├── database-design/
│       │   └── SKILL.md
│       ├── test-engineering/
│       │   └── SKILL.md
│       ├── ai-engineering/
│       │   └── SKILL.md
│       ├── code-review/
│       │   └── SKILL.md
│       └── release-engineering/
│           └── SKILL.md
│
├── apps/
│   ├── api/
│   │   └── src/
│   ├── web/
│   │   ├── src/
│   │   └── public/
│   └── worker/
│       └── src/
│
├── packages/
│   ├── core/
│   │   ├── domain/
│   │   ├── events/
│   │   ├── exceptions/
│   │   └── interfaces/
│   │
│   ├── metadata/
│   │   ├── discovery/
│   │   ├── profiling/
│   │   ├── lineage/
│   │   └── versioning/
│   │
│   ├── execution/
│   │   ├── engine/
│   │   ├── scheduler/
│   │   ├── state/
│   │   └── artifacts/
│   │
│   ├── ai/
│   │   ├── providers/
│   │   ├── structured_output/
│   │   ├── routing/
│   │   └── evaluation/
│   │
│   ├── observability/
│   │   ├── logging/
│   │   ├── metrics/
│   │   └── tracing/
│   │
│   └── integrations/
│       ├── databases/
│       ├── openlineage/
│       ├── dagster/
│       └── storage/
│
├── modules/
│   ├── schema_archaeologist/
│   │   ├── domain/
│   │   ├── application/
│   │   ├── infrastructure/
│   │   └── evaluation/
│   │
│   ├── data_mirage/
│   │   ├── domain/
│   │   ├── application/
│   │   ├── infrastructure/
│   │   └── evaluation/
│   │
│   ├── contract_breaker/
│   │   ├── domain/
│   │   ├── application/
│   │   ├── infrastructure/
│   │   └── evaluation/
│   │
│   ├── intent_compiler/
│   │   ├── parser/
│   │   ├── ir/
│   │   ├── validation/
│   │   ├── compiler/
│   │   ├── runtime/
│   │   └── evaluation/
│   │
│   └── pipeline_autopsy/
│       ├── ingestion/
│       ├── reconstruction/
│       ├── anomaly_detection/
│       ├── root_cause/
│       ├── recovery/
│       └── evaluation/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   ├── e2e/
│   ├── property/
│   └── fixtures/
│
├── benchmarks/
│   ├── schema_archaeologist/
│   ├── data_mirage/
│   ├── contract_breaker/
│   ├── intent_compiler/
│   └── pipeline_autopsy/
│
├── examples/
│   ├── demo_datasets/
│   ├── demo_databases/
│   └── demo_workflows/
│
├── docs/
│   ├── architecture/
│   │   ├── system-overview.md
│   │   ├── domain-model.md
│   │   ├── data-flow.md
│   │   └── security-model.md
│   ├── decisions/
│   ├── development/
│   ├── modules/
│   ├── operations/
│   └── evaluation/
│
├── infra/
│   ├── docker/
│   ├── compose/
│   ├── postgres/
│   └── scripts/
│
└── .github/
    └── workflows/
        ├── ci.yml
        ├── tests.yml
        ├── security.yml
        └── release.yml
```

This is a target structure, not a requirement to create every directory immediately.

## 8.1 Repository rules

Establish these from day one:

1. Modules may depend on shared packages, but shared packages must never depend on modules.
2. Cross-module communication must use documented interfaces or events.
3. Domain logic must not depend on FastAPI, React, or a particular database.
4. LLM responses must be validated before entering domain logic.
5. Every execution must have a traceable ID.
6. Every important operation must emit structured events.
7. Every AI-dependent feature must have an evaluation suite.
8. Every architectural change must have a documented reason.
9. External integrations must be behind adapters.
10. Destructive actions must require explicit authorization.

## 8.2 Documentation to create

| Document | What it answers |
|---|---|
| `PROJECT.md` | What are we building and why? |
| `VISION.md` | What is the long-term product direction? |
| `ROADMAP.md` | What are the phases and priorities? |
| `ARCHITECTURE.md` | How does the platform work? |
| `DOMAIN_MODEL.md` | What are the core entities? |
| `MODULE_BOUNDARIES.md` | What does each module own? |
| `ENGINEERING_STANDARDS.md` | What implementation standards apply? |
| `AI_ENGINEERING.md` | How should AI functionality be developed? |
| `EVALUATION_STRATEGY.md` | How do we measure correctness? |
| `THREAT_MODEL.md` | What are the security risks? |
| `DEFINITION_OF_DONE.md` | What qualifies as completed? |

For Claude Code, keep the root `CLAUDE.md` concise. Put detailed procedures and reference material into skills and documentation. This prevents every session from loading an enormous project manual.

---

# 9. Implementation roadmap

Five genuinely production-quality products in 2–3 months is unrealistic for one developer working evenings and weekends.

However, building a coherent platform with five functional, demonstrable modules in 12 weeks is a reasonable target if the MVPs are aggressively constrained.

Allocate approximately **120–180 focused development hours**, adjusting to actual availability.

## Phase 0 — Product definition and architecture

**Week 1**

Objective: Establish what is being built before committing to implementation.

Deliverables:

- Product vision and requirements.
- Five module specifications.
- Shared domain model.
- Architecture diagrams.
- Module dependency definitions.
- Technology decisions and ADRs.
- Initial GitHub project board.
- Claude Code development harness.

**Exit criteria:** You can explain the platform, each module, and how they interact without relying on implementation details.

## Phase 1 — Platform foundation and Schema Archaeologist

**Weeks 2–3**

Objective: Establish shared infrastructure and deliver the first usable module.

Tasks:

- Initialize monorepo.
- Configure Python, Poetry, and TypeScript.
- Build Docker Compose environment.
- Implement PostgreSQL metadata storage.
- Implement database connectors.
- Implement schema discovery and profiling.
- Build relationship inference.
- Build initial ER visualization.

**Exit criteria:** Connect to an unfamiliar PostgreSQL database and produce a useful schema intelligence report.

## Phase 2 — Data Mirage

**Weeks 4–5**

Objective: Generate synthetic data using discovered metadata.

Tasks:

- Integrate synthetic data generation.
- Implement relational generation.
- Implement statistical fidelity evaluation.
- Add referential integrity validation.
- Add dataset versioning.
- Build original-versus-synthetic comparisons.

**Exit criteria:** Discover a database, generate a synthetic version, and demonstrate measurable fidelity and integrity.

## Phase 3 — ContractBreaker

**Weeks 6–7**

Objective: Establish automated contract testing.

Tasks:

- Integrate Hypothesis and Schemathesis.
- Implement data contracts.
- Implement API contract discovery.
- Build mutation strategies.
- Implement failure minimization.
- Connect test results to metadata.
- Build defect reporting.

**Exit criteria:** Inject known defects and demonstrate their discovery, reproduction, and reporting.

## Phase 4 — Intent Compiler

**Weeks 8–9**

Objective: Introduce reliable AI-assisted execution.

Tasks:

- Define workflow DSL.
- Define typed IR.
- Implement structured model outputs.
- Implement parsing and validation.
- Implement deterministic execution.
- Implement permission checks.
- Build workflow visualization.

**Exit criteria:** Convert natural-language requests into validated workflows and execute them reproducibly.

## Phase 5 — Pipeline Autopsy

**Weeks 10–11**

Objective: Bring everything together through operational intelligence.

Tasks:

- Implement execution-event ingestion.
- Integrate OpenLineage.
- Implement lineage reconstruction.
- Implement failure scenarios.
- Implement anomaly detection.
- Implement evidence-based root-cause ranking.
- Implement recovery recommendations.

**Exit criteria:** Break an integrated workflow, identify its failure, and demonstrate an evidence-backed recovery recommendation.

## Phase 6 — Integration and portfolio polish

**Week 12**

Objective: Turn the five modules into a cohesive portfolio product.

Tasks:

- Complete end-to-end integration.
- Implement shared dashboard.
- Run evaluation benchmarks.
- Conduct security review.
- Optimize resource consumption.
- Complete documentation.
- Create architecture diagrams.
- Record individual module demonstrations.
- Record one integrated platform demonstration.

**Exit criteria:** A recruiter can understand the platform in 60 seconds, and an engineer can reproduce its functionality from the repository.

### Timeline overview

```mermaid
gantt
    title Indicative 12-week DataFoundry roadmap
    dateFormat YYYY-MM-DD
    axisFormat %b %d

    section Foundation
    Product definition and architecture :a1, 2026-01-05, 7d

    section Modules
    Schema Archaeologist :a2, after a1, 14d
    Data Mirage :a3, after a2, 14d
    ContractBreaker :a4, after a3, 14d
    Intent Compiler :a5, after a4, 14d
    Pipeline Autopsy :a6, after a5, 14d

    section Release
    Integration and portfolio polish :a7, after a6, 7d
```

The dates in this illustrative diagram are placeholders; use relative weeks when creating the actual project schedule.

Reserve approximately 20% of available time for unexpected integration problems. If a module slips, reduce its scope rather than borrowing all the time from integration and testing.

---

# 10. Immediate action plan

Before writing code, spend approximately one week producing foundational artifacts.

## Week 1 checklist

- [ ] **Create the platform repository** — Initialize GitHub, monorepo structure, Python and frontend projects.
- [ ] **Write the product vision** — Define the platform's audience, problems, differentiators, and non-goals.
- [ ] **Define the five module specifications** — Document functionality, interfaces, MVP requirements, and acceptance criteria.
- [ ] **Design the shared domain model** — Define assets, schemas, contracts, datasets, workflows, events, and incidents.
- [ ] **Create the architecture diagrams** — System context, module dependencies, execution flow, and deployment architecture.
- [ ] **Create the AI development harness** — CLAUDE.md, skills, subagents, hooks, and development guidelines.
- [ ] **Establish the engineering baseline** — CI, linting, formatting, testing, migrations, Docker, and documentation checks.
- [ ] **Create the first vertical slice** — Connect to PostgreSQL, discover a schema, profile it, and visualize relationships.

---

# 11. Architectural traps to avoid

| Avoid | Instead |
|---|---|
| Five separate applications and databases | One modular platform |
| Five separate LLM integrations | One model adapter interface |
| Building your own data catalog | Integrate with metadata standards |
| Building your own fuzzing engine | Extend Hypothesis and Schemathesis |
| Building your own synthetic generation algorithms from scratch | Integrate SDV and focus on relational fidelity |
| Autonomous SQL execution | Typed, validated execution plans |
| LLM-based root-cause decisions without evidence | Evidence-ranked hypotheses |
| Premature microservices | Modular monolith |
| Excessive abstractions | Introduce shared abstractions when needed |
| Treating AI output as correct | Evaluation and deterministic verification |

Do not make the platform dependent on an LLM.

If Ollama is unavailable:

- Schema Archaeologist should still profile a database.
- Data Mirage should still generate data.
- ContractBreaker should still execute tests.
- Intent Compiler should still validate and execute deterministic workflows where possible.
- Pipeline Autopsy should still reconstruct failures from events.

AI should improve capabilities, not determine whether the application works at all.

---

# 12. Final portfolio positioning

Position the entire initiative as a single flagship portfolio project, with five distinct engineering capabilities.

## DataFoundry

**AI-assisted data engineering and operational intelligence platform**

| Module | Engineering capability | What it demonstrates |
|---|---|---|
| Schema Archaeologist | Data Discovery & Intelligence | Understanding unfamiliar data systems |
| Data Mirage | Synthetic Data Engineering | Generating realistic, validated datasets |
| ContractBreaker | Autonomous Testing & Validation | Finding defects before they reach production |
| Intent Compiler | Reliable AI Execution | Turning operational intent into verified workflows |
| Pipeline Autopsy | Data Operations & Reliability | Investigating and recovering from pipeline failures |

### Core engineering themes

- Data Engineering
- Applied AI
- Backend Architecture
- Distributed Systems
- Testing & Evaluation
- Data Governance
- Observability
- Workflow Automation

Create six portfolio demonstrations:

1. One integrated platform overview.
2. Schema Archaeologist discovery demonstration.
3. Data Mirage generation and evaluation demonstration.
4. ContractBreaker adversarial testing demonstration.
5. Intent Compiler natural-language execution demonstration.
6. Pipeline Autopsy incident investigation demonstration.

The integrated demo is particularly important because it communicates that these are not five unrelated experiments.

## Final recommendations

### 1. Establish the shared data model and architecture first

This distinguishes a cohesive engineering platform from five applications sharing a logo.

### 2. Build Schema Archaeologist first and Pipeline Autopsy last

The former establishes the metadata foundation; the latter demonstrates the value of everything built.

### 3. Treat evaluation, observability, and reproducibility as first-class engineering features

These will probably be the strongest differentiators when a senior engineer reviews the repository.

Your background already gives you a good foundation in data engineering and backend systems. The opportunity is to demonstrate that you can extend those capabilities into applied AI, compiler design, intelligent testing, and autonomous operational systems.

**Deliver five interconnected, measurable, reproducible modules rather than five visually impressive AI applications with no meaningful engineering underneath.**

The ambition should be high: this should look like a small, thoughtfully engineered open-source product, not a collection of portfolio tutorials.

---

## Suggested next deliverable: DataFoundry Architecture & Product Specification

Before implementation, produce a complete specification containing:

- Product requirements and module specifications.
- System context and component architecture.
- Shared domain model and ER diagram.
- Module boundaries and dependency contracts.
- Technology selection and ADRs.
- Repository structure and development standards.
- AI development harness for Claude Code.
- Evaluation and benchmarking strategy.
- Security and threat model.
- 12-week implementation roadmap with milestones and acceptance criteria.

That specification should become the authoritative blueprint for the project, and the Claude Code environment should use it as its primary source of project context.
