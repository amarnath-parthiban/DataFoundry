# 16. A child table's copula sees its parent's dates

Date: 2026-12-08. Status: superseded by [ADR 0022](0022-child-rows-are-dealt-to-parents-that-come-before-them.md) on 2026-12-24; never merged. The direction was chosen by the maintainer on 2026-12-08 for [issue #153](https://github.com/amarnath-parthiban/DataFoundry/issues/153); the design is accepted once it is built and measured. Amends [ticket 101](../../.wayfinder/101-dm-mvp-scope.md), which leaves dates across a Relationship ungenerated.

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

## Held (2026-12-23)

The maintainer decided to hold [pull request #224](https://github.com/amarnath-parthiban/DataFoundry/pull/224), which builds option A, and to prototype links that follow the order of dates first (roadmap items S0.4 and S3.4, decision MD-01). This ADR stays proposed.

- **Measured on the branch:** AdventureWorks' order violations across a Relationship fall from rates up to 0.90 to near 0. Its share of assessed copies too close to a source record is 0.603 and 0.721 on two of three seeds, against a bar of 0.6, so the acceptance above is not met.
- **Until then:** dates across a Relationship stay independent, and a copy can hold impossible date orders.
- **Prototyped and built (2026-12-24):** links that follow the order of dates change no value and miss no new bar. The maintainer accepted them as [ADR 0022](0022-child-rows-are-dealt-to-parents-that-come-before-them.md), which replaces this design. What follows was the plan before that.
- **Next:** once the prototype is measured, the maintainer chooses between merging #224 with its privacy miss documented and merging it behind an option that is off by default.
