# 8. Data Mirage reports show aggregate values, never rows

Date: 2026-11-30. Status: accepted.

## Context

Schema Archaeologist never shows, stores or logs a sample value ([ticket 013](../../.wayfinder/013-events-and-execution-ids.md)). Data Mirage's purpose is to compare source and synthetic distributions, and its output necessarily contains source category labels. Statistical similarity does not prove privacy. Decided in [Privacy-risk audit](../../.wayfinder/104-dm-privacy-audit.md) and [Data Mirage persistence](../../.wayfinder/108-dm-persistence.md).

## Decision

- Data Mirage's HTML and JSON reports may show aggregates of source and synthetic values: binned histograms and category frequencies. Categories with fewer than 5 source rows are grouped as "other". No row is ever shown.
- Generation drops category labels seen in fewer than 5 source rows. Key columns get fresh surrogate values; high-cardinality text becomes random strings.
- Logs never hold values. Fitted generator parameters are never stored.
- Every report says its privacy measurements are risk measurements, not a guarantee or proof of anonymity. Differential privacy is out of scope.

## Consequences

- `docs/THREAT_MODEL.md` records that Data Mirage reports and SQLite output contain aggregate source information and common category labels, and must be handled like the source's own summary statistics.
- The demo can show distribution comparisons.
