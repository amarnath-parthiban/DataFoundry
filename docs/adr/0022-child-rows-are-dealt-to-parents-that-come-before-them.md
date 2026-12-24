# 22. Child rows are dealt to parents that come before them

Date: 2026-12-24. Status: proposed. The maintainer asked for it to be built on 2026-12-24, after the prototype (roadmap item S3.4, decision MD-01). It is accepted when its pull request is merged. It replaces the design of [ADR 0016](0016-child-copula-conditioned-on-parent-dates.md), which was never merged.

## Context

A foreign key was filled without looking at any value, so a copy could hold an order shipped before it was placed: in about 48% of TPC-H's line items, and in up to 91% of rows for one pair of AdventureWorks' columns.

ADR 0016 drew the child's dates from the parent's. That kept the order, and it moved AdventureWorks' copies closer to source records than the privacy bar allows (a distance share of 0.603 and 0.721 against 0.6, on two of three seeds).

The order can also be kept without drawing anything new. Each table's rows are already valid; what is wrong is which parent each one sits under.

## Decision

After every table is generated, the Gaussian copula's child rows are dealt out again over their foreign keys.

- **Which pairs:** a parent's date and a child's date where the parent's is never after the child's in any fitted source row. The measure of date order already finds them.
- **What moves:** every column that is neither a key nor a foreign key moves, together, so a row stays whole. Keys and foreign keys stay in place, so integrity and children per parent do not change.
- **How:** rows are taken by their earliest bound date, and each takes a place whose latest parent date is not after it. A place open to one row is open to every later one, so this seats as many rows as any arrangement could. Among the open places, the choice follows the rank correlation between the two dates in the fitted rows. Rows that fit nowhere fill the places left, at random.
- **In what order:** parents before children. In a loop of tables, one goes first without its links to the tables that wait.
- **When not:** a table whose drawn rows break no pair is left as it was, and so is the independent-marginals baseline. `--generator dp` and `--generator sdv` do not use this step.

## Consequences

- No value is added, dropped or changed. Within one table, every measure of fidelity and privacy keeps its value.
- Measured on five databases with three seeds: no bar is newly missed. TPC-H's broken pairs fall from about 48% to at most 1.0% of rows. On AdventureWorks the mean over 117 to 122 pairs falls from 15% to 2 to 3%, and pairs broken in more than 5% of rows fall from 42 to 45 to 6 or 7. No pair got worse. The figures are in [EVALUATION_STRATEGY](../EVALUATION_STRATEGY.md).
- **Not every order can be kept.** Children per parent are drawn without looking at dates, so too many early children can fall to late parents. `person.businessentitycontact` still breaks its order in 72 to 74% of its 909 rows. The record names every pair and its rate, as before.
- With several pairs, a row is held to the latest of all its parents' dates and the earliest of all its own. That is stricter than the source, so a few rows are left over that a matching of each pair by itself could seat.
- **How long** after its parent a child falls is not kept. In the prototype, the distribution of that gap on TPC-H stayed about as far from the source's as before (KS about 0.5).
- The privacy audit compares each table's rows with the source's. It does not compare a child joined to its parent, before or after this change. The step uses one new summary of the source, the rank correlation above; it reads fitted rows only.
- Rows go one at a time through a heap. The step adds about 6 s to AdventureWorks' 25 s of generation.

## Alternatives

- **Draw the child's dates from the parent's (ADR 0016, #224):** keeps nearly every order, and misses the privacy bar.
- **Swap only the dates across the join:** breaks the correlations inside the child's rows.
- **Leave it and document it:** what shipped until now.
