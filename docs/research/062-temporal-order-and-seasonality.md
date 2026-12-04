# Temporal order and seasonality in Data Mirage (issue #62)

Research result, 2026-12-03, at `aa31d8f`. No code changed. The build needs the decisions at the end.

## Question

Issue #62 asks two things of generated dates:

1. **Order.** A date pair that is ordered in every source row stays ordered: within a table (an order's `shipped_date` after its `order_date`) and across a Relationship (a child's date after its parent's).
2. **Seasonality.** Weekday and month shares stay within a stated tolerance on Pagila and Northwind.

It proposes generating the later date as the earlier one plus a non-negative gap.

## Method

The generator is today's Gaussian copula (`GenerationConfig()` defaults). The blueprint is each benchmark's ground truth, as in `dataset eval`. Northwind ran with seeds 0, 1 and 2, and Pagila with seed 0. All measurements are aggregates.

- **Ordered pair.** Two date or datetime columns `a` and `b`, of the same kind, where `a <= b` in every source row in which both are non-null. A pair across a Relationship joins each child row to its parent row. A Relationship from a table to itself is skipped.
- **Order-violation rate.** The share of generated rows, with both values non-null, where `a > b`.
- **Seasonality similarity.** One minus the total variation distance between the source's and the copy's shares of weekdays, and the same for months. It is 1 when the shares are equal. This is the same form as the categorical column score (ticket 103).
- **What-ifs.** The later date is rebuilt from the generated earlier date plus a gap drawn from the source's gaps, in four variants. The gap is either drawn independently or drawn from rows with the same start weekday. A fourth variant clamps instead: `b = max(b, a)`.

## Results

### Order

| Pair | Source rows | Violation rate (seeds 0, 1, 2) |
| --- | --- | --- |
| Northwind `orders.order_date <= required_date` | 830 | 5.8%, 5.9%, 7.6% |
| Northwind `orders.order_date <= shipped_date` | 809 | 51%, 48%, 54% |
| Northwind `employees.birth_date <= hire_date` | 9 | 0 |
| Northwind `employees.hire_date <= orders.*` (across a Relationship) | 830 | 0 |
| Pagila `rental.last_update <= return_date` | 15,861 | 0 |
| Pagila `rental.rental_date <= return_date` | 15,861 | not measurable (below) |
| Pagila, 15 pairs across Relationships (all `last_update`) | 2 to 16,044 | 0 |

- Within a table, the copula breaks order wherever the gap is small next to the column's spread. Northwind ships within days of a two-year order range, so about half the shipped dates come out before their order date.
- Across Relationships, both benchmarks show no violations. Their parent and child date ranges do not overlap: employees were hired before 1995 and orders begin in 1996. Pagila's `last_update` columns are nearly constant load timestamps. Nothing guarantees order when ranges overlap.
- Pagila `rental.rental_date` is in a unique Key (`rental_date, inventory_id, customer_id`). `_surrogates` fills every non-text, non-UUID Key column with the integers `1..n`, so the copy's `rental_date` holds integers, not timestamps. This is a separate bug. Until it is fixed, Pagila's one real ordered pair cannot be measured, and a gap model cannot anchor on it.

### Seasonality

| Column | Rows | Weekday | Month |
| --- | --- | --- | --- |
| Northwind `orders.order_date` | 830 | 0.89 to 0.91 | 0.94 to 0.96 |
| Northwind `orders.required_date` | 830 | 0.85 to 0.91 | 0.92 to 0.95 |
| Northwind `orders.shipped_date` | 809 | 0.89 to 0.90 | 0.92 to 0.94 |
| Pagila `rental.return_date` | 15,861 | 0.99 | 1.00 |
| Pagila `last_update` and `create_date` columns | one distinct value each | 1.00 | 1.00 |

- Northwind's orders fall on weekdays only. The copula reads its empirical marginal by interpolating between sorted neighbours, so about 10% of generated dates land on a weekend. If each generated date is instead the nearest observed source date, `order_date` scores a weekday similarity of 0.97 to 0.98.
- Northwind's `employees` has 9 rows, too few for shares to mean anything.

### What-ifs for the later date (Northwind, seeds 0, 1, 2)

| Variant | `shipped_date` weekday | `required_date` weekday | Violations |
| --- | --- | --- | --- |
| Today | 0.89 to 0.90 | 0.85 to 0.91 | 48% to 54%, and 6% to 8% |
| Start plus a gap drawn independently (the issue's proposal) | 0.69 to 0.73 | 0.89 to 0.91 | 0 |
| Start plus a gap drawn from rows with the same start weekday | 0.94 to 0.97 | 0.89 to 0.91 | 0 |
| Clamp `b = max(b, a)` | 0.84 to 0.87 | 0.85 to 0.91 | 0, but 49% to 55% of shipped gaps become 0 (source: 0%) |

Month similarity stays between 0.91 and 0.96 in every variant.

- A gap drawn independently breaks the weekday of the later date: a weekday order plus a random number of days lands on any day.
- `required_date` is almost always `order_date` plus 28 days, so its weekday follows the start date's. Its similarity is capped by `order_date`'s.
- Clamping keeps the order but invents same-day shipping in half the rows. It is not worth building.

## Recommendation

1. **Measure first.** Add to the record, for each ordered pair found on the fitted rows: the pair and its violation rate. For each date or datetime column with at least 100 non-null rows and more than one distinct value: its weekday and month similarity. These are new Fidelity rows beside the column, pair and Relationship scores (ticket 103).
2. **Within a table, generate the later date as start plus a non-negative gap.** Draw the gap's copula position as today, but read it from the source gaps of rows with the same start weekday. Use all gaps when a weekday has fewer than 5 rows, matching `rare_label_min_rows`. When a column follows several others, anchor it on the row-wise latest of them. This makes the violation rate 0 by construction. The model fits on fitted rows only, so the privacy holdout is unchanged.
3. **Decode dates to the nearest observed source date** instead of interpolating between neighbours. This lifts Northwind's weekday similarity from about 0.90 to about 0.97. It never produces a date the source lacks. That is not a row copy, but the privacy audit should be re-run to confirm.
4. **Across Relationships, measure but do not condition yet.** Neither benchmark has a violation, and conditioning needs a parents-first column pass that reads each child row's parent position from the link arrays `generate` already builds. Build it when a benchmark shows a violation. Issue #55 (cross-table correlation) changes the same pass.
5. **Tolerance.** Weekday and month similarity of at least 0.90 per measured column, as a new pass-bar line (version 3). With recommendations 2 and 3 both benchmarks should pass; today Northwind misses it.
6. **Fix the date-in-a-Key bug first.** Key columns of date or datetime type should get unique dates, not `1..n`. Pagila's ordered pair depends on it.
7. **Later:** event sequences per entity (the issue's third step) stay out of scope.

## Decisions needed before building

- **The gap model.** The issue proposes an independent gap. The data favours a gap drawn per start weekday. Is that variant acceptable?
- **Nearest observed date.** This changes how every date column is generated (ticket 101's empirical marginal), not only ordered ones.
- **The pass bar.** Should the 0.90 seasonality floor and zero order violations join the bar as version 3 (ticket 106), or only be reported?
- **The record.** New Fidelity fields are additive in the JSONB record, so no migration is needed. Do they bump `DATASET_SCHEMA_VERSION`?
- **Spurious pairs.** Load timestamps such as Pagila's `last_update` produce ordered pairs by chance. A gap model keeps them ordered at no cost. Should the record list them, or only pairs with more than one distinct value on each side?
