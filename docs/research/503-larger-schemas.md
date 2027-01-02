# Larger and badly named schemas to evaluate on (ticket 503)

Researched on 2027-01-01. No dataset, dump or software was downloaded. **Counted** means a script
read the project's own schema files that day and counted table and foreign key (FK) statements. A
loaded database can differ. Ticket 518 chooses; this note only recommends. MusicBrainz, the sealed
holdout, was not looked at.

## Shortlist for ticket 518

1. **Evergreen** (library system): the best all-round fit. Native PostgreSQL, 436 tables, FKs,
   table inheritance, history tables, and sample rows in the same GPL repository.
2. **DHIS2, Sierra Leone demo** (health information): 473 tables, 989 FKs, long names with no
   word breaks, 84 to 90 MB. Settle the data's licence first: none was found.
3. **Apache OFBiz** (ERP): 842 entities, and the best test of composite and inherited keys. It has
   the simplest licence (Apache-2.0), but its own loader must build the database.
4. **MIMIC-IV demo with MIMIC-IV-ED demo**: small, but real data from separate hospital systems
   that share patient and admission identifiers. Use it for links between sources.
5. **GitLab, schema only**: 1,498 tables. Use it for time, memory and load on the source, not for
   accuracy that depends on values.

For bad names, add a **renamed copy** of a benchmark already in use (see "Names"). It costs no
download and isolates the effect of the name. **Koha** is a good spare, or a later holdout: only
its counts and the names of its history tables were read here.

## Candidates

| Candidate | Tables | Declared FKs | Data | Licence | Download | Why it is hard |
|---|---|---|---|---|---|---|
| Evergreen | 436 counted, plus 11 history tables made by a function | Yes, 754 references | Included: sample files for 123 tables | GPL-2.0 or later | About 21 MB of SQL in the repository | 25 PostgreSQL schemas, inheritance, history |
| DHIS2 | 473 counted in the base schema; later migrations change this | Yes, 989 | Included: demo dump | Code BSD-3-Clause; data not stated | 84 to 90 MB compressed, by version | Run-together names, 314 composite primary keys, 9 audit or history tables |
| OFBiz 24.09 | 842 entities counted | Yes, 1,964; 171 are composite | Small demo, about 0.8 MB of XML | Apache-2.0 | Repository size not checked | Composite keys, shared primary keys; 582 relations marked as having no FK |
| GitLab | 1,498 counted | Yes, 1,987; 56 composite | Must be generated | MIT outside `ee/`; the schema file is outside it | 3 MB schema file | Scale, partitions; 265 tables have links kept outside the database |
| Koha | 304 counted | Yes, 432 | Developer sample set in a separate repository | GPL-3.0 | Sample size unverified | `deleted*` and `old_*` copies of live tables |
| Magento 2 | 334 counted | Yes, 380 | Sample data repository | OSL-3.0 | About 80 MB (GitHub's figure) | One attribute model over many tables; `_tmp`, `_idx` and `_replica` copies |
| Kuali Coeus | About 790, replayed from migrations, without sequence stand-ins; approximate | Yes, 795 statements | Demo scripts; coverage unverified | AGPL-3.0 | Unverified | Abbreviated names such as `KRIM_PND_NM_MT`; last push 2018 |
| SAP Business One demo, in SNAILS | 2,588 (paper) | Not stated | Included | SNAILS repository Apache-2.0; SAP data not stated | Google Drive; size unverified | The least natural names of the nine SNAILS databases |
| BEAVER | 812 (paper, version 3) | Not stated | Anonymised MySQL dump | MIT on the dataset card | 262 MB; terms must be accepted | Real private warehouses |
| iDempiere | 697 model classes, so tables are approximate | Unverified | Seed database with a demo company | GPL-2.0 | Unverified | ERP with module prefixes |
| Moodle | 499 counted | No: 624 documented, none created | Must be generated | GPL-3.0 | n/a | Undeclared, but with an answer key |
| ERPNext with Frappe | 792 document types with a table | None found in the schema builder | Must be generated | GPL-3.0 and MIT | n/a | 2,459 links exist only in application metadata |

**Almost nothing declared:** OpenEMR (314 tables, 6 FKs, GPL-3.0) and PrestaShop (247, none, OSL-3.0). **Under 200
tables:** OpenMRS core (119, 448 FKs, MPL-2.0) and the wiki system MediaWiki (66, none, GPL). **Not counted:**
Odoo, whose tables depend on the installed modules.

## Names, composite and inherited keys, history

- **Names.** SNAILS labels identifiers Regular, Low or Least natural, and publishes maps from each
  native name to versions at the other levels. Do the same here: rename a benchmark with a fixed
  map, keep its data and keys, and compare recall on both copies. DHIS2 adds a real case, such as
  `categoryoptiongroupsetusergroupaccesses`.
- **Composite keys.** OFBiz has 171 composite FKs and GitLab 56. Koha has one.
- **Inherited keys.** In OFBiz, `Person` and `PartyGroup` each use `partyId` as their primary key
  and as an FK to `Party`. Evergreen uses PostgreSQL's `INHERITS`, for example six payment tables
  under `money.bnm_payment`. PostgreSQL does not pass primary or foreign keys to child
  tables, so score those tables separately.
- **History tables.** Evergreen makes 11 audit copies, Koha has `deletedbiblio`, `old_issues` and
  others, and DHIS2 has tables such as `datavalueaudit`. A copy repeats its parent's columns and
  values, so it invites false Relationships.
- **Undeclared, with an answer key.** Moodle's install files, Frappe's `Link` fields and GitLab's
  loose foreign keys record relationships the database does not declare. They are closer to an
  inherited database than a schema with its constraints stripped.

## Two systems that share an identifier

- **MIMIC-IV demo** (31 tables in the official build script, 15.4 MB zip) with **MIMIC-IV-ED
  demo** (6 tables, 95.5 KB). Both are ODbL 1.0, open without credentials, and cover the same 100
  patients. The hospital module comes from the hospital-wide record system and the ICU module from
  MetaVision. The official constraint script declares 12 FKs from ICU to hospital tables, on
  `subject_id` and `hadm_id`. Load the modules as separate DataSources and use those 12 as ground
  truth. This is de-identified patient data: read the terms before use.
- **Synthea into OMOP.** Synthea generates patients, and OHDSI's ETL copies them into the OMOP
  model (39 tables, 178 FKs), keeping the original patient id. All three are Apache-2.0. The ETL
  also needs vocabulary files, whose terms were not checked. The link is exact by construction, so
  it is an easy case.
- **ChEMBL** (71 tables, CC BY-SA 3.0, 1.9 GB for PostgreSQL) stores UniProt accessions, but is
  large for what it adds.

No pair of 200-table applications with a shared, labelled identifier was found.

## Evaluating on real schemas without publishing them

- **Run on the owner's machine.** Valentine ran its ING Bank tests on the bank's own machines. It
  published scores, a description and the tables' shapes, not the data.
- **Report anonymous labels.** Microsoft's PowerPivot FK detector was scored on six customer
  databases, named only REAL-1 to REAL-6, with the declared FKs as ground truth. It reported false
  positives twice: strictly, and again without plausible FKs that nobody had declared. Empty
  tables caused missed keys.
- **Publish a stand-in.** An SAP study could not legally release its customer tables. It released
  a public dataset altered to look like them. Scores fell in a similar way, but not to the same
  values.
- **Release an anonymised copy.** BEAVER did this, and keeps a private test set.
- **Send the code, return aggregates.** In OHDSI network studies each site opts in, reviews and
  runs the package behind its firewall, checks the output and the minimum cell counts, and returns
  only aggregates.

**What this suggests for 518.** The owner runs one command against their own declared keys. It
writes a small, readable file: counts of tables and keys, hits, misses and false claims by class,
and time taken. It holds no table, column or value. The owner reads it before sending it. Report
it apart from the benchmarks, without a pass bar, and say that declared keys may be incomplete.

## Cautions for 518

- **Sparse demo data.** Most tables in a demo may hold few or no rows. Report recall for all
  tables and for tables with rows. How many are filled is unknown until each database is loaded.
- **Licences.** GPL, AGPL, OSL and ODbL sources should be fetched on demand, and never committed.
  Whether derived ground truth may be committed to this MIT repository is a question for the
  maintainer. Deriving it at run time, as ticket 015 does, avoids it.
- **Loading.** Evergreen's scripts create functions and need eight extensions; OFBiz runs its own
  Java loader. Both execute project code, so load them in a throwaway container.
- **DHIS2 data.** The project says it comes from the Sierra Leone implementation. Check it for
  personal data as well as for a licence.

## Sources

All read on 2027-01-01. Repositories were read at their default branch unless a branch is named.

- Evergreen: <https://github.com/evergreen-library-system/Evergreen> (`Open-ILS/src/sql/Pg`,
  `Open-ILS/tests/datasets/sql`, `COPYING`)
- DHIS2: <https://github.com/dhis2/dhis2-core> (`dhis2_base_schema.sql`),
  <https://databases.dhis2.org> (sizes from response headers), <https://dhis2.org/downloads/>
- OFBiz: <https://github.com/apache/ofbiz-framework/tree/release24.09> (`entitydef`,
  `entityengine.xml`)
- GitLab: <https://gitlab.com/gitlab-org/gitlab> (`db/structure.sql`, `LICENSE`,
  `config/gitlab_loose_foreign_keys.yml`),
  <https://docs.gitlab.com/development/database/loose_foreign_keys/>
- Koha: <https://github.com/Koha-Community/Koha> (`kohastructure.sql`),
  <https://gitlab.com/koha-community/koha-misc4dev>
- Magento: <https://github.com/magento/magento2> (`db_schema.xml` files),
  <https://github.com/magento/magento2-sample-data>
- Kuali Coeus: <https://github.com/kuali/kc> (`coeus-db-sql`, MySQL scripts)
- SNAILS: <https://github.com/KyleLuoma/SNAILS>,
  <https://adalabucsd.github.io/papers/TR_2025_SNAILS.pdf>
- BEAVER: <https://arxiv.org/abs/2409.02038>, <https://beaverbench.github.io>,
  <https://huggingface.co/datasets/beaverbench/beaver-table>
- iDempiere: <https://github.com/idempiere/idempiere>
- Moodle: <https://github.com/moodle/moodle> (`install.xml` files, `sql_generator.php`)
- ERPNext and Frappe: <https://github.com/frappe/erpnext>, <https://github.com/frappe/frappe>
- PrestaShop: <https://github.com/PrestaShop/PrestaShop>; OpenEMR:
  <https://github.com/openemr/openemr>; MediaWiki: <https://github.com/wikimedia/mediawiki>
- OpenMRS: <https://github.com/openmrs/openmrs-core> (2.9 schema snapshot),
  <https://openmrs.atlassian.net/wiki/spaces/docs/pages/26273323/Demo+Data>
- MIMIC: <https://physionet.org/content/mimic-iv-demo/2.2/>,
  <https://physionet.org/content/mimic-iv-ed-demo/2.2/>,
  <https://mimic.mit.edu/docs/iv/modules/>, <https://github.com/MIT-LCP/mimic-code>
- Synthea and OMOP: <https://github.com/synthetichealth/synthea>,
  <https://github.com/OHDSI/ETL-Synthea>, <https://github.com/OHDSI/CommonDataModel>
- ChEMBL: <https://ftp.ebi.ac.uk/pub/databases/chembl/ChEMBLdb/latest/>
- Valentine: <https://arxiv.org/abs/2010.07386>; PowerPivot:
  <https://www.microsoft.com/en-us/research/wp-content/uploads/2016/04/FKPowerPivot.pdf>
- PostgreSQL inheritance: <https://www.postgresql.org/docs/18/ddl-inherit.html>
- SAP study: <https://arxiv.org/abs/2504.10950>; OHDSI:
  <https://ohdsi.github.io/TheBookOfOhdsi/NetworkResearch.html>
