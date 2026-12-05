---
id: "015"
title: Holdout rotation and a second sealed holdout
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["004", "008", "011"]
---

## Question

Ticket 008's sealed holdout, CTU Financial, has been scored at two releases ([#37](https://github.com/amarnath-parthiban/DataFoundry/issues/37)). 0.1.0 scored a Relationship recall of 0.625, the maintainer knew it, and the model changed before 0.2.0 scored 8 of 8. A holdout that informed one round of development is no longer sealed for the next, so 0.2.0's score cannot be told apart from adaptation. When does a holdout retire, what replaces CTU Financial, and what becomes of it?

## Known

- [Ground-truth benchmark databases](004-benchmark-databases.md) named two stretch candidates, downloaded on demand: another CTU relational database, or MusicBrainz. The issue prefers a database larger than 8 tables, with declared keys to derive ground truth from.
- [Schema Archaeologist evaluation](008-sa-evaluation.md) set the one-shot rule: dumped once, pinned by sha256, never examined during development, scored once per release and reported apart.
- CTU Financial's dump, pin and ground truth follow that rule: a SQLite file in `<DATAFOUNDRY_BENCHMARK_DIR>/holdout/`, and `source.json` and `ground_truth.json` committed in `evaluation/holdout/ctu_financial/`.
- 0.1.0's three missed Relationships are recorded as `unclassified` in `reports/v0.1.0/holdout.json`.

## Resolution

Decided 2026-12-05 by the maintainer, on #37.

- **Rotation rule:** a holdout retires after the first scored evaluation that materially influences model or system changes. One holdout is sealed at a time. `SEALED_HOLDOUT` and `RETIRED_HOLDOUTS` in `evaluation/benchmarks.py` are the registry, and a release scores the holdout `SEALED_HOLDOUT` names ([RELEASE.md](../docs/RELEASE.md), step 8). When a score leads to a change, the holdout moves to `RETIRED_HOLDOUTS`, and a new one is sealed before the next release that changes the model.
- **CTU Financial retires.** Its 0.1.0 score informed the 0.2.0 model work. It stays in the evaluation as an unsealed, benchmark-grade reference: its committed pin and ground truth stay, `scripts/evaluate_holdout.py ctu_financial` still scores it, and its numbers are reported as a reference, not as a holdout result. It is not added to the leave-one-database-out benchmarks yet, because that retrains the model; that is follow-up work.
- **MusicBrainz is the new sealed holdout,** from MetaBrainz's official sample data dump (not the full dump), with the schema scripts of `metabrainz/musicbrainz-server` at a pinned commit. Ground truth is the declared primary keys, unique constraints, plain unique indexes and foreign keys among the tables the sample holds, under the usual counting rule. Partial and expression indexes declare no Key. It is first scored at the next release that changes the model.
- **Safeguards for its one download:**
  - https from the official sources only, after any redirect too: `data.metabrainz.org` for the dump, and the GitHub repository at a pinned commit for the schema.
  - Every file's URL, size and sha256, the dump's version and timestamp, and the download date are recorded in `evaluation/holdout/musicbrainz/source.json`. Once pinned, a rerun of the script rebuilds the file from those downloads, and refuses any download or result that does not match its pin.
  - The downloads and the SQLite file built from them live in `<DATAFOUNDRY_BENCHMARK_DIR>/holdout/`, the downloads in their own new directory, and are never committed.
  - The schema scripts are parsed, never run. They are refused if they hold anything but schema declarations (tables, indexes, constraints, sequences, types and comments), SQL the parser does not read (`$$`, `/*`, a backslash outside quotes, an escaped quote in an `E'...'` string), or anything the PostgreSQL benchmarks' tripwire refuses. Functions, triggers, views, extensions and collations are not downloaded. The archive is read as a stream, regular files only, within caps on a row's length and on its unpacked size.
  - Nobody inspects the contents, prints a table or column name, or looks at the model's claims on it, before a release scores it with `scripts/evaluate_holdout.py`, the only code that evaluates it.
  - The seal covers the dump's values, and the model's claims on them. It cannot cover the schema: MusicBrainz's schema scripts are public on GitHub, and anyone may have read them. Keeping table and column names out of the development process avoids tuning to them, but a holdout result is evidence about unseen values, not about an unseen schema.
  - Unlike CTU Financial's, its ground truth is not committed. It is derived from the pinned file's declarations when the holdout is scored, so its answers never enter the repository.
- **Holdouts by name:** `scripts/dump_holdout.py <name>` and `scripts/evaluate_holdout.py <name> <out>`.
- **Failure classes:** holdout misses are classified by the benchmarks' classifier, from the structure and the claims only, never from values. That was already the case at 0.1.0. Its three CTU misses stay `unclassified`, because none of the classes applies. Each is single-column (not composite missed), and the holdout has no injected orphans (not dirty data). Each child column has exactly its parent key's name, so its name similarity is 1.0 (not a naming mismatch). The other classes describe false positives. Whether each was never a candidate or was scored under the threshold cannot be told from the stored 0.1.0 report, which keeps no candidate scores; finding out would mean reading candidate features computed from the values.

## Result

MusicBrainz was downloaded once on 2026-12-05 and dumped with `scripts/dump_holdout.py musicbrainz`: the sample dump `20261201-000001` (schema sequence 31) and the schema scripts of release `v-2026-09-21.0`, the production release that wrote the dump. The script printed only counts: 238 of the schema's 370 tables have data in the sample, with 25,547,990 rows, and the counting rule gives 363 Keys and 473 Relationships. The SQLite file is 2,400,387,072 bytes. Every download and the file are pinned in `evaluation/holdout/musicbrainz/source.json`. After the security review hardened the parser and the reader (redirects, pins enforced, caps, stricter splitting), the pinned scripts still parse to the same declarations, and a rebuild from the pinned downloads gave the pinned sha256. Nobody has looked at its contents or scored it.
