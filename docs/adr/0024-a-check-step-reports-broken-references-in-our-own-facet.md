# 24. A check step reports broken references in our own OpenLineage facet

Date: 2026-12-24. Status: accepted by the maintainer on 2026-12-24. It builds option A of [ticket 218](../../.wayfinder/218-pa-sa-check-step.md) for [issue #83](https://github.com/amarnath-parthiban/DataFoundry/issues/83), and keeps [ADR 0009](0009-pipeline-autopsy-deterministic-ranker.md): the ranker still reads stored events only.

## Context

Schema Archaeologist can say that a column refers to a table and that some of its values have no match there. Pipeline Autopsy can use that as Evidence only if it arrives in an ExecutionEvent. No standard OpenLineage facet holds an inferred Relationship. Events are stored as received and never changed (rule 10), so the shape of a facet is hard to change once events carry it.

## Decision

- **The facet** is `dataFoundry_brokenReferences`, an output dataset facet, `DataFoundryBrokenReferencesOutputDatasetFacet`. Both names follow [OpenLineage's rule for custom facets](https://openlineage.io/docs/spec/facets/).
- **Its content** is a list of findings, each with three fields: `claim`, Schema Archaeologist's subject key, such as `finding:orphaned_values:warehouse.sales(TrackId)->staging.tracks(TrackId)`; `distinctCount`, the distinct values of the referring column; and `missingCount`, how many of those have no match. It holds names and counts, never a value or an example ([ticket 209](../../.wayfinder/209-pa-interface-persistence.md)). An empty list means that the check ran and found nothing.
- **Its version** is in `_schemaURL`, `urn:datafoundry:facets:1-0-0:DataFoundryBrokenReferencesOutputDatasetFacet`. A change to a field makes a new version, read beside the old one. `_producer` names Schema Archaeologist and its algorithm version.
- **Reading** is strict and quiet. A facet that is malformed or of another version is no input to the ranker, as with a standard facet, and never rejects the event.
- **The ranker** compares each claim's `missingCount` with the healthy runs whose same output was checked. A healthy check without the claim counts as 0. With fewer than 5 checked healthy runs there is no comparison. The claim is the metric's name in the Evidence of the Job whose output carries the facet.
- **The step** is optional and off by default. It runs after each join Job, on the tables that Job read and wrote, with a containment floor of 0.01 in place of Schema Archaeologist's 0.9.

## Alternatives

- **The standard [`dataQualityAssertions` facet](https://github.com/OpenLineage/OpenLineage/blob/main/spec/facets/DataQualityAssertionsDatasetFacet.json)** (1-2-0). An assertion passes or fails on one column of the dataset. The second table and the counts would go into its free-form `params`, so the shape that the detector needs would be our own convention inside a standard facet, with no version of its own.
- **More columns in `dataQualityMetrics`,** as `orphanCount` is today. The claim names two tables, and that facet describes one.
- **Schema Archaeologist's default containment floor.** Under it a column refers to a table only if 90% of its distinct values match. The simulated failures break more than that, so the Relationship disappears, and the Finding with it: none of the benchmark's 18 broken-reference cases got one ([results](../EVALUATION_STRATEGY.md#the-check-step-issue-83)).
- **Blaming the Job that wrote the referring table.** It would put the claim on the cause when that Job broke the references. When the referenced table is short instead, as after a late input, it would blame a Job that did nothing wrong.

## Consequences

- The claim is Evidence of the join, which the ranker usually explains by its cause and discounts. On the benchmark it never reaches a Suspect at or above the threshold, so `investigation.json` and the API hold it and no page shows it.
- An Investigation of events without the facet is exactly what it was, so the ranking's algorithm version stays 2. No code before this wrote the facet, so no stored Investigation had one to read.
- The facet cannot say that a check missed the Relationship. A Relationship that is found in the failing run only, with orphans that were always there, looks like a new failure.
- The schema URL is a name, not an address that resolves. A producer outside this repository needs this ADR, or a published JSON Schema, to write the facet.
- Any producer can write the facet, so a claim is untrusted text, as every node id and column name in an event already is. It is escaped in the report and in the terminal. A claim longer than 1,000 characters, more than 1,000 findings, or a count above 2^63 - 1 makes the facet malformed.
