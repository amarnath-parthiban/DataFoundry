# 11. SDV is an optional generator behind the `Generator` port

Date: 2026-12-03. Status: accepted. Amends [ADR 0007](0007-own-generators-no-sdv.md).

## Context

ADR 0007 kept SDV out of Data Mirage: not installed, not an extra, not a baseline. It left a `Generator` port so a later ticket could add an adapter. The blueprint names SDV as the natural generator to compare against, and issue #63 asks for that comparison. SDV is under the Business Source License 1.1, which is not open source. `sdv` 2.2 pulls in torch, pandas, scikit-learn, boto3 and about 40 packages in all. The user approved the extra on 2026-12-03.

## Decision

- `datafoundry-data-mirage[sdv]` is an optional extra (`sdv>=2.2,<3`); from the workspace, `uv sync --extra sdv`. The default install, CI and the core never depend on it. Nothing imports SDV unless the `sdv` generator is asked for.
- The adapter, `data_mirage.infrastructure.sdv_generator`, fits SDV's `GaussianCopulaSynthesizer` per table on the columns the built-in generator models, using the same fitted rows. Keys, links, the 20% holdout and the columns made at random come from the built-in generator. The integrity check, fidelity, privacy audit and pass bar are therefore the same for both. The baseline stays the built-in independent-marginals generator.
- Not HMA: SDV's multi-table model would replace Data Mirage's key and link generation, so the comparison would no longer isolate the column model. HMA's model also grows with table count and depth, and AdventureWorks has about 70 tables. Not CTGAN: training on CPU is slow and adds nothing to a copula against copula comparison.
- `generate --generator sdv` and `dataset eval --generator sdv` select it. `scripts/sdv_comparison.py` writes the published comparison to `reports/mirage/sdv-comparison/`.
- SDV keeps labels seen in fewer than `rare_label_min_rows` rows. Its output is audited, not filtered, so the privacy audit reports them.

## Consequences

- Installing the extra accepts SDV's licence. The README and threat model say so.
- SDV 2.x has no public seed, so the adapter calls the private `_set_random_state`. The extra stays pinned below 3.
- The lockfile carries SDV and torch, though nothing installs them by default.
- The adapter's tests skip unless the extra is installed, so CI does not run them.
