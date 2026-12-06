---
id: "109"
title: Differentially private generator
labels: [wayfinder:research]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: ["104", "105"]
---

## Question

[Privacy-risk audit](104-dm-privacy-audit.md) put differential privacy out of scope: the audit measures risk and is no guarantee. Issue #60 asks whether a DP generator behind the `Generator` port ([The SDV question](105-dm-sdv.md)) could give a guarantee at a fidelity cost. It asks what such a generator would and would not cover, how fidelity and the audit move with epsilon on the benchmarks, and whether to ship it, keep it as an experiment or drop it.

## Resolution

Decided by the maintainer on 2026-12-05 (issue #60, labelled `needs-decision`):

- **Fund the research now.** Its prerequisites, issues #52 (the rare-copy miss in `sales.currencyrate`) and #59 (the membership-inference test), are closed.
- **Epsilon:** determine the best value, over a range chosen with a stated reason.

The research, on 2026-12-05, chose the following. The full write-up is [docs/research/060-differentially-private-generator.md](../docs/research/060-differentially-private-generator.md), and the results are in [`reports/mirage/dp-experiment/`](../reports/mirage/dp-experiment/curves.md).

- **Method:** DPCopula's Kendall variant (Li, Xiong and Jiang, EDBT 2014), per table, on the modelled columns, in `data_mirage.domain.dp` with numpy and scipy only. Each column gets a noisy histogram, with two-sided geometric noise at sensitivity 2. Each pair of columns gets a noisy Kendall's tau-a, with Laplace noise at sensitivity 4/n, scaled to a tau-b by ties estimated from the noisy histograms. The correlation is sin(pi tau / 2). Keys, links, the holdout and the columns made at random come from the built-in generator, as for SDV (ADR 0011).
- **Budget split:** per table, half to the histograms, evenly over the columns, and half to the correlations, evenly over the pairs; a table with one modelled column spends it all on that column. Neighbouring sources differ in one row's values of one table (bounded DP), so row counts are public by definition.
- **Not covered**, so the guarantee holds only if these are taken as public: row counts; keys, links and children-per-parent counts; the columns made at random; which columns are modelled and how; each binned column's range and decimal places; the value set of each label column and of each column with at most 50 distinct values; the whole record (fidelity, audit, charts). A row that alone sets a column's range or holds a value no other row holds is not protected. A person with several rows spends epsilon once per row, and each generation from the same source spends it again (k datasets cost k times epsilon; nothing tracks the total).
- **Noise:** from `random.SystemRandom`, never the seed, which is recorded. It is drawn in floating point from a 53-bit uniform (a `shortcut:` in the code), so the guarantee is (epsilon, delta of about 2^-53) at best. Rows are drawn from the noisy model with the seed, as post-processing.
- **Range:** a 1-2-5 log grid from 0.1 to 10 per table. e^epsilon, the bound on how much one row changes the odds of an output, runs from 1.11 to about 22,000 over it: from a strong guarantee to a nominal one. Seeds 0, 1 and 2 on Chinook and TPC-H SF0.01 (SQLite), against pass bar version "3", with the built-in copula beside them.
- **Best value: 2 per table.** It is the smallest epsilon on the grid at which both benchmarks meet the column and pair fidelity bars in every seed. Chinook scores column 0.920 and pair 0.922 there, against the copula's 0.968 and 0.923; TPC-H meets both bars at every epsilon. With the "beats the baseline" bar too, it is 5. TPC-H's columns are nearly independent (baseline 0.996), so correlation noise costs more than it gains there. That says nothing about data quality.
- **Audit:** at every epsilon, the distance attack's judged AUC on TPC-H is 0.515 to 0.535, against 0.596 for the copula, and the judged distance share stays within its bar. At 0.5 and below, small Chinook tables (all under the 125 held-out rows the bar judges) copy rare fitted combinations more than the copula does, by 0.13 to 0.29 over their natural rate. Values that one or two rows hold survive the noise and are generated, because the value set itself comes from the source.
- **Three fixes, all free of budget, were found on the way.** A number column with few distinct values is binned by value. A long-tailed positive column is binned by equal ratios. Tau-a is scaled up for ties. Without the first two, Chinook's median column fidelity was 0.74 at epsilon 10. Without the third, its median pair fidelity stopped at 0.84 even with no noise.
- **Recommendation: keep it as an experiment** ([ADR 0013](../docs/adr/0013-dp-generator-stays-an-experiment.md)). `--generator dp --epsilon <e>` on `generate` and `dataset eval`, labelled experimental, never the default, and with no default epsilon. ADR 0013 lists what would have to change before it could ship as a guarantee.
- **PostgreSQL run (2026-12-06):** Northwind, Pagila and AdventureWorks, same grid and seeds, in `reports/mirage/dp-experiment-postgres/`. No epsilon meets the whole bar on any of the three. Northwind misses column fidelity even at 10 (0.842 against the copula's 0.897). Pagila meets every bar from 0.2 up except "beats the baseline". AdventureWorks misses the DCR share at every epsilon (judged share about 0.66-0.68 against the copula's 0.58), and also the fidelity bars at 0.1 and 0.2. The copula itself passes on Northwind and Pagila and misses only the rare-copy bar on AdventureWorks. This supports keeping the generator an experiment.
