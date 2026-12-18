# 16. A child table's copula sees its parent's dates

Date: 2026-12-08. Status: proposed. The direction was chosen by the maintainer on 2026-12-08 for [issue #153](https://github.com/amarnath-parthiban/DataFoundry/issues/153); the design is accepted once it is built and measured. Amends [ticket 101](../../.wayfinder/101-dm-mvp-scope.md), which leaves dates across a Relationship ungenerated.

## Context

Data Mirage draws each table from its own Gaussian copula, parents before children. Date order within a table is kept by a repair that swaps draws between generated rows (#136, #158). Date order across a Relationship is not kept: a child's date is drawn without seeing its parent's.

- In the copy, TPC-H's three pairs of `orders.o_orderdate` against `lineitem` dates break in about 48% of rows (ticket 101 measures these pairs; it does not generate them). AdventureWorks has such pairs up to 0.93. Northwind's and Pagila's have no violations.
- A prototype drew each child date as its parent's date plus a fitted gap. The gap was drawn blind to the parent's value, so on Northwind order dates followed each employee's regenerated hire date, and their 1 − KS fell from about 0.96 to about 0.60.

Three options were weighed:

- **A. Condition the child's copula on its parent's date:** the already generated parent date becomes an input column of the child's copula, and the child's date is drawn as a gap from it.
- **B. Repair after generation:** swap child dates across the join, as #158 does within a table. Cheap, but it distorts the spread per parent, the prototype's failure.
- **C. Accept and document:** report the violation rates as a known limit.

## Decision

Option A, when it is built. It is P3: after #149 (TPC-H SF1 latency) and the ContractBreaker MVP, which the build order puts next.

- For each Relationship whose source has a date pair in a fixed order, the child's copula is fitted with the parent's date joined on as a conditioning column. Generation reads the generated parent's value and draws the child's columns conditioned on it.
- The child's date is generated as a gap from the parent's date, from the fitted gaps, and the joined parent column is not written to the copy.
- A Relationship with several parent dates, or a child with several parents, conditions on one parent date per pair; which one is decided while building and recorded here.

## Consequences

- The child's copula now carries one column from its parent, so the privacy audit is rerun on every benchmark: the joined row is closer to a source row than either table alone. No rare-copy rate may exceed its bound.
- Acceptance (issue #153): violation rates across a Relationship near 0 on TPC-H and AdventureWorks, no fidelity bar newly missed, no rare-copy rate over its bound, measured with three seeds as #158 was.
- Generation time grows by one join per conditioned Relationship; it is measured on TPC-H SF1 with `scripts/mirage_latency.py`.
- `docs/THREAT_MODEL.md`, `docs/EVALUATION_STRATEGY.md` and ticket 101 are updated when it is built.

## Measured (2026-12-17, issue #153, not yet accepted)

Built on branch `feat/mirage-cross-table-date-order`, measured with `dataset eval` (three seeds, pass bar version 3) against `main`.

Drawing the child's date as the parent date plus a gap from the fitted gaps, as decided above, kept every cross-table order but broke the column bars: on date columns with a few repeated values, such as AdventureWorks' `modifieddate`s, the gap read beside a generated parent rarely lands on the child's own values. 1 − KS fell to 0.18–0.31 on five AdventureWorks columns; Northwind seed 1 missed the column-fidelity bar (0.845) and TPC-H seed 1 missed copula-beats-baseline.

Three variants were then measured on the seeds that missed:

| Variant | AdventureWorks column fidelity | AdventureWorks assessed DCR share | Bars newly missed |
| --- | --- | --- | --- |
| Parent date plus gap (this ADR) | 0.961–0.966 | 0.57–0.89 | Northwind, TPC-H, AdventureWorks DCR |
| Repair only, no conditioning (option B) | 0.98 | 0.72–0.86 | TPC-H copula-beats-baseline, AdventureWorks DCR |
| Child's own date, copula conditioned on the parent date, residual repair | 0.968–0.969 | 0.55–0.72 | AdventureWorks DCR on seed 2 |
| The same, conditioned only where the ranges overlap | 0.971–0.974 | 0.56–0.72 | AdventureWorks DCR on seeds 1 and 2 |

The last is on the branch, measured on all five benchmarks and three seeds:

- Cross-table date orders: AdventureWorks' violated pairs fall from 48–49 (rates up to 0.90) to 0 on seeds 0 and 1 and one pair at 0.2 on seed 2; TPC-H's and Northwind's are 0.
- Chinook, Northwind, Pagila and TPC-H pass every seed, as on `main`.
- AdventureWorks, which already misses the rare-copy bar on every seed, now also misses the DCR share on seeds 1 (0.603) and 2 (0.721, `sales.specialofferproduct`); its median column fidelity falls from about 0.99 to about 0.97, and its largest assessed rare-copy excess rises from about 0.0025 to up to 0.009.
- AdventureWorks takes about 7% longer (119 s against 111 s). TPC-H SF1 latency with `scripts/mirage_latency.py` is not yet measured.

The likely cause of what remains: a foreign key hands out the source's children-per-parent counts shuffled over the generated parents, so which parent date a child row sees is not the source's, and conditioning on it carries that mismatch into the child's date. The acceptance above ("no fidelity bar newly missed") is not met. Open for the maintainer: accept with AdventureWorks' DCR miss documented, keep this proposed until links follow parent attributes, or take option C.
