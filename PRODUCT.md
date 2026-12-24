# Product

<!-- impeccable:product-schema 1 -->

Inferred from the repository (`CLAUDE.md`, `README.md`, `.wayfinder/`, `docs/adr/`) on 2026-12-17, while the maintainer was away. Their only answers this session were the scope: redesign both the GitHub Pages landing page and the local web page, and publish the landing page. Confirm or correct any line below.

## Platform

web

## Users

- Reviewers of a portfolio piece: hiring managers and senior data or platform engineers. They arrive from the GitHub README or a link, on a laptop, and decide in a few minutes whether the work is real and honest. (inferred)
- The maintainer and other data engineers running DataFoundry locally. They use `datafoundry serve` to browse sources, runs, datasets, Investigations and Plans, and to record Verdicts on inferred claims. (inferred from ticket 019)

## Product Purpose

DataFoundry is a local-first data engineering workbench of five modules:

- Schema Archaeologist infers Keys and Relationships.
- Data Mirage generates synthetic relational copies.
- Pipeline Autopsy ranks root causes.
- ContractBreaker tests APIs against their contracts.
- Intent Compiler compiles typed Intents into approved Plans.

Success means each module is evaluated, demoable and honest about where it misses its own pass bar.

## Positioning

Every module is measured against a pass bar set before its results, on benchmarks with known answers, with a sealed holdout opened once per release. Each release publishes where it misses. Its claims carry their Evidence, and the LLM is optional and checked against that Evidence.

## Operating Context

- The public website explains the platform and its results: a front page, one page per module, a scorecard, the architecture and how to start. `apps/site` generates it from the release reports (ADR 0023).
- Release reports are static, self-contained pages beside it, published from `reports/` by `pages.yml` on each tag. They load only files from this site and fetch nothing from another host.
- The local page runs on 127.0.0.1 under a strict Content Security Policy: no inline script or style, no external fonts or CDNs.

## Capabilities and Constraints

- Released report pages keep the look they were published with (ADR 0012). They inline the shared report kit (`packages/report_kit`, copied to `reports/kit.css`).
- The website's CSP allows only same-origin styles, scripts and images. Every page is complete without the script.
- The local API is read-only, except for Verdicts that carry the page's CSRF token. Names in the data come from untrusted sources, so they are shown as text and never as HTML.
- No downloads without the maintainer's OK, which includes web fonts.

## Brand Commitments

- Name: DataFoundry.
- Voice: plain, precise, evidence-first. It states misses as plainly as passes.
- Use the vocabulary of `GLOSSARY.md`: Key, Relationship, Finding, Evidence, Verdict, Suspect, Violation, Plan.
- Visual: the report kit's tokens, light and dark, system faces, and tables (ADR 0012). The website adds its own layer, described in `DESIGN.md`: a stamp and a temper color for each module.
- The five modules are a workbench, not a pipeline. Name a connection only if it is built, and mark a planned one as planned.

## Evidence on Hand

- The release evaluation JSON files under `reports/`: pass bar checks with their thresholds, actual values and results.
- The run, dataset, Investigation and Plan reports.
- `reports/v0.2.0/demo.gif`.
- There are no testimonials, users or adoption figures. Do not invent any.

## Product Principles

1. Show the measurement next to the claim.
2. State a miss where a reader looks for the result, never in a footnote.
3. Work offline and fetch nothing from another host.
4. Keep the same vocabulary and look across the CLI, the reports and the page.
