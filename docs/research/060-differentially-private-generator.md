# A differentially private generator for Data Mirage (issue #60)

Research result, 2026-12-05. Decisions in [ticket 109](../../.wayfinder/109-dm-differential-privacy.md) and [ADR 0013](../adr/0013-dp-generator-stays-an-experiment.md). The prototype is `data_mirage.domain.dp`, behind the `Generator` port; the experiment is `scripts/dp_experiment.py`, and its output is in [`reports/mirage/dp-experiment/`](../../reports/mirage/dp-experiment/curves.md).

## Question

Ticket 104 left differential privacy (DP) out of scope: the privacy audit measures risk and is no guarantee. Issue #60 asks what a DP generator that fits the Gaussian copula would cost in fidelity across epsilon, what it would and would not cover, and whether to ship it, keep it as an experiment or drop it. The maintainer asked for the best epsilon to be determined.

## Method

The prototype follows DPCopula's Kendall variant (Li, Xiong and Jiang, "DPCopula: Differentially private data synthesis for high-dimensional data via copula functions", EDBT 2014), per table, on the columns the built-in generator models (`marginal` and `categorical`). Keys, links, the 80/20 split and the columns made at random come from the built-in generator, as with the SDV adapter (ADR 0011), so the integrity check, fidelity, privacy audit and pass bar mean the same for every generator.

- **Neighbours.** Two sources are neighbours when one row of one table has different values (bounded DP). The row count is then public by definition. Each table's model is fitted on its fitted 80% only.
- **Budget split.** A table's epsilon is split in half. One half goes to the marginals, evenly over the modelled columns. The other half goes to the correlations, evenly over the pairs of columns. A table with one modelled column spends it all on that column. By sequential composition the table's model is epsilon-DP. Tables hold disjoint rows, so one row's change touches one table only.
- **Marginals.** Each column gets a noisy histogram. Bin 0 counts nulls; a column the schema says is not nullable gets none. A label or boolean column, or a number, date or time column with at most 50 distinct values (`categorical_max_distinct`), gets one bin per value. Any other number, date or time column gets 32 equal-width bins over its range. If the column is positive and its maximum is over 100 times its minimum, the bins are equal-ratio instead, so a long tail does not fill one bin. Changing one row moves two counts by one, a sensitivity of 2, so each count gets two-sided geometric noise (the discrete Laplace) with parameter exp(-epsilon/2). Then, as post-processing: negative counts become 0, a value under 5 noisy rows is dropped (ticket 104's k), and a column left empty keeps its largest bin. A draw picks a bin, then reads a binned column uniformly within the bin, rounded to integers or to the source's decimal places.
- **Correlations.** For each pair of modelled columns, Kendall's tau-a over the fitted rows (nulls lowest). Changing one row changes at most n - 1 of the n(n - 1)/2 pairs, each by at most 2, so tau-a moves by at most 4/n. It gets Laplace noise of scale (4/n)(pairs)/(epsilon/2). Ties shrink tau-a, so it is scaled up to a tau-b with tie counts estimated from the noisy histograms (post-processing, no budget). The correlation is sin(pi tau / 2), made positive definite like the built-in copula's.
- **Sampling.** Rows are drawn from the noisy model with the run's seed: post-processing, so the seed costs nothing. The noise itself comes from the operating system's random source (`random.SystemRandom`), never from the seed, because the seed is recorded and seeded noise could be subtracted. So a `dp` dataset cannot be made again from its record.

## What is covered and what is not

The guarantee holds only if every step is DP. In this prototype, the steps below are not DP, so the epsilon-DP statement holds only if they are taken as public:

| Step | Private? |
|---|---|
| Each modelled column's distribution (shares of values, bins, nulls) | yes, epsilon/2 split over the columns |
| Each pair of modelled columns' rank correlation | yes, epsilon/2 split over the pairs |
| Row counts | no: copied (public under bounded DP, but the source's own) |
| Keys, links, children-per-parent counts | no: the source's counts, shuffled over the generated parents |
| Columns made at random (text shapes, byte lengths) | no: shapes and lengths come from the source |
| Which columns are modelled, and how (distinct-value counts, all-null columns) | no |
| A binned column's minimum and maximum, and its decimal places | no: they set the bins, so extremes carry over |
| The value set of a label column, and of a column with at most 50 distinct values | no: the values are the source's; only their counts are noisy |
| The 80/20 split | not private, and not needed: held-out rows are never used to fit |
| The record: fidelity, privacy audit, charts | no: computed from the source without noise |
| A person with several rows, in one table or across tables | covered at epsilon once per row at best (group privacy) |
| Several generations from the same source | each spends epsilon again: k datasets cost k times epsilon (`dataset eval`'s three seeds too), and nothing tracks the total |

The private rows hold for neighbouring sources that agree on every non-private row of the table above. They give no protection to a row that alone sets a column's range or holds a value no other row holds. The privacy audit's rare-label check covers non-number columns only, so a rare value of a few-valued number or date column that survives the noise raises no warning.

Two further limits:

- **Floating-point noise.** The geometric and Laplace draws use floating-point exponentials from `SystemRandom`. Textbook floating-point Laplace samplers leak through the low bits of their output (Mironov, "On significance of the least significant bits for differential privacy", CCS 2012). Here the noisy values are never released directly; they become histogram shares and correlations, and only rows drawn from them are released. Each exponential also starts from a 53-bit uniform, which caps how far a draw reaches, so the guarantee is (epsilon, delta of about 2^-53) at best. The gap is still unproven, so the code marks it as a `shortcut:`, to be replaced by an exact discrete sampler before the generator could ship.
- **Not an audited library.** The arithmetic is tested, including tau-a's sensitivity as a Hypothesis property, but nobody has reviewed it as a DP implementation.

## Epsilon range

A 1-2-5 log grid from 0.1 to 10: 0.1, 0.2, 0.5, 1, 2, 5 and 10, per table. Epsilon bounds how much one row can change the odds of any output, by a factor of e^epsilon: about 1.11 at 0.1, 2.7 at 1, 7.4 at 2, 150 at 5 and 22,000 at 10. So the grid runs from a strong guarantee to a nominal one, two decades around 1, which is where DP synthetic-data work usually reports its results. Below 0.1 the noise already swamps Chinook's tables; above 10 the bound no longer means much. Each epsilon ran with seeds 0, 1 and 2, and the built-in copula ran beside it as the no-DP reference.

## Results

Measured on Windows on 2026-12-05 with Chinook and TPC-H SF0.01 (SQLite), pass bar version "3", ground-truth blueprints as in `dataset eval`. Each cell is the mean over seeds 0, 1 and 2, with the range in brackets when it is wider than 0.01. The noise comes from the operating system, so a rerun differs within about these ranges. `curves.json` has every mean, low and high; each epsilon's `mirage_evaluation.json` has every seed.

### Fidelity against epsilon

Bars: median column fidelity at least 0.85, median pair fidelity at least 0.90, and the generator beats the independent-marginals baseline on pair fidelity.

| Epsilon per table | Chinook column | Chinook pair | TPC-H column | TPC-H pair | Bars missed |
|---|---|---|---|---|---|
| 0.1 | 0.730 | 0.837 [0.628, 0.976] | 0.918 | 0.943 | Chinook column and pair; both beat-baseline |
| 0.2 | 0.765 | 0.870 [0.787, 0.940] | 0.968 | 0.977 | Chinook column and pair; TPC-H beat-baseline |
| 0.5 | 0.874 | 0.874 [0.839, 0.901] | 0.986 | 0.986 | Chinook pair; TPC-H beat-baseline |
| 1 | 0.903 | 0.897 [0.864, 0.927] | 0.992 | 0.994 | Chinook pair; TPC-H beat-baseline |
| **2** | 0.920 | 0.922 | 0.993 | 0.994 | TPC-H beat-baseline |
| 5 | 0.951 | 0.921 | 0.994 | 0.997 | none |
| 10 | 0.955 | 0.913 | 0.993 | 0.998 | none |
| copula, no DP | 0.968 | 0.923 | 0.992 | 0.997 | none |
| baseline (pair) | | 0.754 | | 0.996 | |

- **Chinook** (11 tables of 5 to 8,715 rows, eight of them under 500) needs epsilon 2 for both fidelity bars in every seed. Below that, pair fidelity varies widely between seeds: the correlation noise is (4/n)(pairs)/(epsilon/2), large for a small table with several columns.
- **TPC-H** (8 tables of 5 to 60,175 rows, five of them over 1,000) meets both fidelity bars at every epsilon tried. It misses "beats the baseline" up to epsilon 2 because its columns are nearly independent. The baseline scores 0.996, so any correlation noise costs more than the copula gains, and at 0.994 the DP copula sits 0.002 below it. That bar measures the copula's value, not the data's quality. EVALUATION_STRATEGY.md notes that on TPC-H even the no-DP copula sits within seed noise of the baseline.
- **Cross pairs** (a parent's column against a child's, reported only) do not improve with epsilon on Chinook (0.61 to 0.81 against the copula's 0.76): links come from the built-in generator, so nothing ties a child's values to its parent's in either.

### The privacy audit against epsilon

Max over tables, mean over seeds. "Judged" means over tables with at least 100 held-out rows for the distance share and the membership AUC, and 125 for the rare-copy rate, as the pass bar and the page judge them (ticket 104).

| Epsilon per table | Chinook rare-copy excess, all tables | Chinook judged DCR share | Chinook judged AUC | TPC-H judged DCR share | TPC-H judged AUC |
|---|---|---|---|---|---|
| 0.1 | 0.287 [-0.008, 0.487] | 0.514 | 0.502 | 0.554 | 0.518 |
| 0.2 | 0.254 [0.029, 0.400] | 0.500 | 0.512 | 0.528 | 0.531 |
| 0.5 | 0.129 [-0.008, 0.284] | 0.502 | 0.518 | 0.528 | 0.515 |
| 1 | -0.007 | 0.507 | 0.508 | 0.520 | 0.535 |
| 2 | -0.007 | 0.507 | 0.521 | 0.518 | 0.522 |
| 5 | -0.007 | 0.504 | 0.509 | 0.518 | 0.524 |
| 10 | -0.007 | 0.503 | 0.511 | 0.522 | 0.533 |
| copula, no DP | -0.007 | 0.524 | 0.519 | 0.528 | 0.596 |

- **Membership inference** falls to near chance. On TPC-H the distance attack's AUC drops from 0.596 with the copula to 0.515 to 0.535 at every epsilon tried, so fitted rows no longer sit measurably nearer the generated rows. Chinook's judged tables were already near 0.5.
- **The distance share** stays within its bar at every epsilon, as it does for the copula.
- **Exact copies** do not change: Chinook's maximum is 1.0 at every epsilon, as with the copula. In a small table with one or two modelled label columns, any generator that keeps the labels copies rows on those columns (ticket 104). TPC-H has none.
- **Rare copies rise at small epsilons, in small tables.** At 0.1 to 0.5, some Chinook table copies rare fitted combinations well above its natural rate (by 0.13 to 0.29 on average), where the copula does not. The tables are all under the 125 held-out rows the bar judges, so no run misses on it. The cause is the value set: the noise is large next to a small table's counts, so values that only one or two rows hold survive the k = 5 threshold, and the generator emits them. A count's noise is DP, but whether a value exists at all comes from the source. This is the uncovered step the coverage table lists. A threshold that grows with the noise (keep a value only if its noisy count is above about k + (2/epsilon) log(1/delta)) would make the value set (epsilon, delta)-DP and stop this. It is the first fix to make before shipping.

### What the first version got wrong

The first version binned every number, date or time column into 32 equal-width bins, and fed the correlation tau-a as it is. On Chinook, its median column fidelity was 0.74 at epsilon 10, against the copula's 0.97. Even with no noise (epsilon 10^9), its median pair fidelity was 0.84, against 0.91. A per-column trace found the causes:

- `UnitPrice` holds two values, 0.99 and 1.99. Read uniformly across a bin, its draws spread between them, and its KS complement fell to 0.05. Now a column with at most 50 distinct values gets one bin per value. That makes its value set as non-private as a label column's.
- `Track.Bytes` has a long tail, so one equal-width bin held nearly every row, and it scored 0.48. Equal-ratio bins bring it to 0.94.
- Label columns and few-valued columns tie heavily, and ties shrink tau-a, so the copula came out weaker than the data. Scaling tau-a up to a tau-b, with ties counted from the noisy histograms, brings the no-noise pair fidelity to 0.91.

None of the three spends budget. The tie counts come from the noisy histograms. The bin choices use ranges and value sets, which the coverage table lists as not private.

### The best epsilon

The smallest epsilon on the grid that meets both fidelity bars in every seed on both benchmarks is **2 per table**. With the "beats the baseline" bar too, it is 5, but that bar fails on TPC-H for a reason that is not data quality (above). At epsilon 2, one row changes the odds of any output of its table's model by at most e^2, about 7.4. This holds only for the modelled columns' values, given everything the coverage table lists as public. Larger tables need less: TPC-H meets the fidelity bars at 0.1, and a budget could scale with each table's rows. The PostgreSQL benchmarks below would show where Northwind (smaller) and AdventureWorks (larger, wider) fall.

## Recommendation

Keep the generator as an experiment ([ADR 0013](../adr/0013-dp-generator-stays-an-experiment.md)): selectable with `--generator dp --epsilon <e>`, labelled experimental, never the default. Do not ship it as a guarantee, because:

1. structure (row counts, links), ranges and value sets, and the whole record are outside the budget;
2. the value set's leak is measurable: rare copies rise at small epsilons;
3. the noise sampler is floating point.

Do not drop it either. At epsilon 2 per table it keeps fidelity within the bars on both benchmarks and brings the distance attack on TPC-H to near chance. The ADR lists, in order, what would have to change before it could ship.

## Runs left for the maintainer

PostgreSQL was not reachable for this run. The same script runs the PostgreSQL benchmarks against a maintenance database:

```sh
# DATAFOUNDRY_BENCHMARK_DATABASE_URL must be set (see docs/EVALUATION_STRATEGY.md)
uv run python scripts/dp_experiment.py reports/mirage/dp-experiment-postgres northwind pagila adventureworks
```

Or one epsilon at a time through the CLI:

```sh
uv run datafoundry dataset eval --benchmark northwind --benchmark pagila --benchmark adventureworks --generator dp --epsilon 2
```
