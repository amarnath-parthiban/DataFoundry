---
id: "502"
title: Prior art for inferring business entities, column meaning and sensitive columns
labels: [wayfinder:research]
status: closed
assignee:
parent: "500"
blocked_by: []
---

## Question

What is known to work, with no documentation and poor names, for three separate tasks?

- Grouping tables into business entities ("these seven tables describe a Customer"): schema summarization, table clustering, entity-type discovery.
- Column meaning: semantic type detection from values, statistics and neighbours, with and without a language model.
- Sensitive columns: rule, dictionary and model approaches, including Microsoft Presidio, and their published error rates.

For each: accuracy on schemas the method had not seen, what it costs to run locally at $0, the labelled datasets that exist and their licences, and whether it works from names and statistics alone, since `analyze --no-values` stores no source value.

Not a decision. It recommends methods, baselines and metrics for tickets 513, 514 and 518.

## Research result (2027-01-01)

The write-up and sources are in [docs/research/502-semantic-discovery-prior-art.md](../docs/research/502-semantic-discovery-prior-art.md). Nothing was downloaded.

- **The main answer:** no published method was found that does any of the three tasks reliably on an unseen schema from names and statistics alone. DataFoundry would have to measure this itself.
- **Business entities:** the nearest published method (Yang and others, 2009) scores and clusters tables by structure. No benchmark on unseen schemas and no labelled set with a usable licence was found.
- **Column meaning:** Sherlock and Sato report a weighted F1 of 0.89 and 0.925, on the corpus they were built on and from column values. Open models score 0.61 to 0.63 on one set and 0.29 to 0.36 on a harder one. Accuracy from names alone is unknown.
- **Sensitive columns:** Presidio (MIT) reads values, does not judge column names, and says it cannot find everything. A 2025 study gives it an average macro F1 of 0.61 on structured data.
- **Recommended for 513:** rules over Relationships and Roles first, a closed list of meanings, and an optional local model that picks from the list or abstains.
- **Recommended for 514:** names and patterns first, which works with `--no-values`; values only when the user allows it; always a candidate with a reason.
- **Recommended for 518:** hand-made labels, whole schemas sealed for each task, and results on unseen schemas never pooled with the rest.
- **Not verified:** the numbers of Yang 2009, Schuyler, EmSI, ConStruM and PIIBench, and several dataset licences.

**A caution for ticket 513:** the write-up suggests grouping tables by connected components of strong Relationships. In a normal database nearly every table is connected, so that alone would put them all in one group. It needs a rule for where to cut, such as by Role or by how central a table is.
