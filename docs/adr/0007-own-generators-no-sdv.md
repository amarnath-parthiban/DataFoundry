# 7. Data Mirage uses its own Gaussian copula generators, not SDV

Date: 2026-11-30. Status: accepted; amended by [ADR 0011](0011-sdv-as-an-optional-generator.md), which offers SDV as an optional extra.

## Context

The blueprint suggested SDV as the generation baseline. SDV is under the Business Source License 1.1, not an open-source license ([Tooling landscape check](../../.wayfinder/002-tooling-landscape.md)). synthcity is Apache-2.0 but pulls in torch. numpy and scipy are already in the lockfile. Decided in [Data Mirage MVP scope and generators](../../.wayfinder/101-dm-mvp-scope.md) and [The SDV question](../../.wayfinder/105-dm-sdv.md).

## Decision

Data Mirage fits a Gaussian copula per table over empirical marginals, with numpy and scipy, and keeps an independent-marginals generator as its baseline. Relational structure comes from children-per-parent distributions over Schema Archaeologist's Keys and Relationships. Neither SDV nor synthcity is installed, offered as an extra, or used as a baseline. Generators sit behind a `Generator` port.

## Consequences

- No new dependencies and no license caveat in the default install.
- Fewer generator kinds than SDV offers; a later ticket can add an adapter behind the port.
- Output is deterministic for a given source, config, seed and version.
