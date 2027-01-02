---
id: "503"
title: Larger and badly named schemas to evaluate on
labels: [wayfinder:research]
status: closed
assignee:
parent: "500"
blocked_by: []
---

## Question

Which public databases would show whether discovery works beyond teaching examples? The largest benchmark today is AdventureWorks, with about 70 tables.

- Schemas of 200 tables or more with declared foreign keys, from open-source applications such as ERP, health record, e-commerce and wiki systems. For each: table count, declared keys, whether data comes with it or must be generated, licence and download size.
- Cryptic or abbreviated names, composite and inherited keys, history tables.
- Two or more systems that share an identifier, for links between sources.
- How others have evaluated on real customer schemas without publishing them, such as running the evaluation on the owner's machine and returning only scores.

MusicBrainz is the sealed holdout (ticket 015): do not open it, or read or report anything about its structure. Download nothing. Not a decision. It recommends a shortlist for ticket 518.

## Research result (2027-01-01)

The write-up and sources are in [docs/research/503-larger-schemas.md](../docs/research/503-larger-schemas.md). No dataset was downloaded. Table and foreign key counts come from a script over each project's own schema files, so a loaded database can differ. The sealed holdout was not looked at.

- **Shortlist for 518:**
  1. Evergreen, a library system: 436 tables, 754 foreign key references, GPL-2.0 or later, with sample data.
  2. The DHIS2 Sierra Leone demo, health information: 473 tables, 989 foreign keys, a dump of 84 to 90 MB.
  3. Apache OFBiz 24.09, an ERP: 842 entities, 1,964 relations of which 171 are composite, Apache-2.0, little demo data.
  4. The MIMIC-IV demo with its emergency department demo, for links between sources: small, ODbL, and 12 links its own script declares.
  5. GitLab's schema without data: 1,498 tables and 1,987 foreign keys, for time and load only.
  - Koha (304 tables, GPL-3.0) is a spare, or a later holdout.
- **Bad names:** the SNAILS study publishes lists of less readable names. Renaming a benchmark already in use and comparing recall on both copies shows the effect of names alone.
- **Links documented outside the database:** Moodle, ERPNext and GitLab keep many of their links in application files. That is closer to an inherited database than a benchmark with its constraints removed.
- **Private schemas:** others ran the evaluation on the owner's machine and published scores only. For DataFoundry: the owner runs one command, reads a small file of counts with no names or values, and then sends it.
- **Cautions:** many demo tables may be empty, so give recall for all tables and for tables with rows. Evergreen and OFBiz run project code when they load, so load them in a throwaway container.
- **Not verified:** the licence of the DHIS2 demo's data, which also needs a check for personal data; several download sizes; and how many tables hold rows.
