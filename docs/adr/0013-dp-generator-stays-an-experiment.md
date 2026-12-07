# 13. The differentially private generator stays an experiment

Date: 2026-12-05. Status: accepted by the maintainer on 2026-12-06, after the PostgreSQL run in [ticket 109](../../.wayfinder/109-dm-differential-privacy.md) found no epsilon that meets the whole pass bar on Northwind, Pagila or AdventureWorks. Amends [ADR 0007](0007-own-generators-no-sdv.md) for this generator only.

## Context

Ticket 104 put differential privacy (DP) out of scope: the privacy audit measures risk and says it is no guarantee. Issue #60 asked whether a DP generator behind the `Generator` port could give users who need a guarantee one, at a fidelity cost, and asked for a decision to ship it, keep it as an experiment, or drop it. On 2026-12-05 the maintainer funded the research and asked for the best epsilon to be determined. Ticket 109 records the method, the epsilon range and the results; [docs/research/060-differentially-private-generator.md](../research/060-differentially-private-generator.md) has the full write-up.

The prototype, `data_mirage.domain.dp`, follows DPCopula's Kendall variant: a noisy histogram per modelled column and a noisy Kendall's tau per pair of columns, per table, with numpy and scipy only. What it shows:

- **Fidelity:** on a 0.1 to 10 grid, TPC-H SF0.01 meets the column and pair fidelity bars at every epsilon. Chinook, whose tables are mostly small, meets them from epsilon 2 per table, the best value on the grid. With the "beats the baseline" bar too, it is 5: TPC-H's columns are nearly independent, so correlation noise costs more than it gains.
- **Audit:** the distance attack's AUC on TPC-H falls from 0.596 with the copula to 0.515 to 0.535. But at epsilons of 0.5 and below, small Chinook tables copy rare combinations more than the copula does, because the value sets come from the source.
- **Coverage:** the guarantee covers each table's noisy value shares and rank correlations of the modelled columns only, for neighbouring sources that agree on everything else; a row that alone sets a column's range or holds a value no other row holds is not protected. Row counts, keys, links and children-per-parent counts, the columns made at random, value ranges and decimal places, the value sets of label and few-valued columns, and the whole record (fidelity, audit and charts, computed from the source) are not private. A person with many rows spends epsilon once per row, and each generation from the same source spends it again; nothing tracks the total. A guarantee for a SyntheticDataset needs every one of these made DP or declared public by the user.
- **Noise:** it is drawn from the operating system's random source in floating point, which is known to leak in theory (Mironov, 2012), and each draw starts from a 53-bit uniform, so the guarantee is (epsilon, delta of about 2^-53) at best until an exact sampler replaces it. It is not an audited DP library.

## Decision

- **Keep it as an experiment.** `generate --generator dp --epsilon <e>` and `dataset eval --generator dp --epsilon <e>` select it; neither is the default, and both help texts say "experimental". `generate` prints what the epsilon leaves out after every `dp` run. Nothing else changes: the default stays the Gaussian copula, and the baseline the independent-marginals generator.
- **Not shipped as a guarantee:** with structure, ranges, value sets and the record outside the budget, calling the output differentially private would overclaim. The threat model says what is and is not covered.
- **Not dropped:** the noise and post-processing seams are in place, the fidelity cost on larger tables is small, and the experiment script makes each step below measurable.
- **Epsilon is per table**, and `GenerationConfig.epsilon` records it. Only `dp` takes one; it is required there, with no default. The research suggests 2 for experiments, the smallest epsilon on the grid that kept both benchmarks within the fidelity bars.
- **Noise does not come from the seed.** The seed is in the record, so seeded noise could be subtracted. Drawing rows from the noisy model is post-processing and stays seeded. So a `dp` dataset cannot be made again from its record: this departs from ADR 0007's "deterministic for a given source, config, seed and version" for this generator only.

## Consequences

- To ship it as a guarantee, in order: an exact discrete sampler (or snapping) for the noise; a DP or user-supplied range and value set per column; a value-set threshold that scales with the noise, so a value one row holds is not generated; DP children-per-parent counts and row counts (or a documented decision that they are public); a per-person budget across tables; the record's aggregates computed with noise or left out for `dp` datasets. Each is its own issue.
- The privacy audit still runs on `dp` output, and its measurements stay risk measurements. DP bounds every attack in theory, but this prototype's guarantee does not cover what the audit's copy tests mostly see in small tables: a value set taken from the source.
- `mirage_evaluation.json` gains `max_assessed_membership_auc` per seed for every generator: the largest membership AUC over the tables whose distance share is judged.
- `dataset eval --generator dp` is not part of CI or the weekly run.
