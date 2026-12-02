# 9. Pipeline Autopsy ranks its own simulated pipeline deterministically; the LLM only narrates

Date: 2026-12-02. Status: accepted.

## Context

The brief describes Pipeline Autopsy as an LLM-assisted investigator of real pipeline failures, built on Dagster and OpenLineage. Research found no public benchmark of injected pipeline failures, that the OpenLineage Python client only emits events, that Dagster is a heavy second format, that simple statistics over a known lineage graph rank causes about as well as complex methods, and that LLM agents fail on propagated failures ([ticket 201](../../.wayfinder/201-pa-event-formats.md), [ticket 202](../../.wayfinder/202-pa-rca-prior-art.md)). The budget is 50–70 hours, and every AI feature needs an evaluation suite (rule 6) and must not be needed (rule 11). Decided in [MVP scope](../../.wayfinder/203-pa-mvp-scope.md), [event ingestion](../../.wayfinder/204-pa-event-ingestion.md), [ranking](../../.wayfinder/210-pa-ranking-method.md) and [the LLM's role](../../.wayfinder/208-pa-llm-role.md).

## Decision

- Pipeline Autopsy investigates only a pipeline it ships and runs itself, over Chinook, so every failure scenario has known ground truth.
- Its only input is OpenLineage RunEvent JSON, parsed and validated by its own Pydantic models behind an `EventSource` port. No `openlineage-python`, Marquez or Dagster dependency.
- Suspects are ranked by a deterministic, hand-set algorithm: one detector per failure class with robust z against at least 5 healthy runs, and a discount for nodes explained by an earlier upstream anomaly. Nothing is fitted.
- The LLM only writes an optional Narration of the top 3 Suspects. It never ranks, and a Narration whose citations, numbers or leading cause disagree with the Investigation is rejected.

## Consequences

- The evaluation measures the ranker on a benchmark we built, not on real incidents; the README must say so.
- External pipelines (#77), LLM re-ranking (#85) and calibrated confidence (#78) need new decisions before they are built.
- Ranking works with Ollama down, and its results are reproducible from stored events, config and algorithm version.
