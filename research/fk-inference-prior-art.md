# Prior art for relationship inference

Ticket: `.wayfinder/003-fk-inference-prior-art.md`. Researched 2026-11-28.

Evidence tags: **[P]** = read in the primary paper text (PDF). **[A]** = from the abstract, project page or repo README only. **[S]** = secondhand or search-snippet only, verify before relying on it.

## Direct answer

Inferring keys from data is a well-mapped problem with a three-layer stack:

1. **Exact dependency discovery** finds *all* valid candidates. Unique column combinations (UCCs) give PK candidates (DUCC, HyUCC). Inclusion dependencies (INDs) give FK candidates (SPIDER, BINDER, MIND, FAIDA). These are packaged in Metanome and, more recently, Desbordante. They are correct and complete but not selective: they return every dependency that happens to hold, so most results are spurious.
2. **Candidate ranking** separates real keys from spurious dependencies. Rostin et al. (2009) classify INDs with 10 features and a supervised model. Zhang et al. (2010) rank by a "Randomness" (earth-mover distance) score and assume PKs are known. HoPF (Jiang and Naumann, 2019/2020) scores PK and FK candidates jointly with a fuzzy-name score and a histogram score, plus pruning rules.
3. **Products** mostly stop at naming conventions (SchemaSpy, SchemaCrawler weak associations, Power BI autodetect) or a review workflow over profiling output (Informatica FK inference with approve/reject).

Failure modes recur across the literature: coincidental value overlap (small integer ID ranges, status codes), inconsistent naming, PK-to-PK / one-to-one and transitive FKs, composite keys, search-space and output explosion, and reliance on exact (not approximate) profiles. Confidence is rarely a calibrated, explained probability. It is a classifier label (Rostin), a rank cut at a top-X% (Zhang), or a summed heuristic score (HoPF).

Credible gap for a portfolio project: an open, local, SQL-native, Python implementation of a HoPF-style pipeline (UCC + IND + scoring + pruning) on PostgreSQL and SQLite, whose output is an explainable evidence record per candidate (each feature value and its contribution), evaluated on public benchmark schemas with ground truth. See the last section.

## Per-approach summary

### Unary and n-ary inclusion dependency discovery

**SPIDER** (Bauckmann, Leser, Naumann, Tietz, "Efficiently Detecting Inclusion Dependencies", ICDE 2007) [A]
- Does: exact unary IND discovery. Sorts each column's distinct values and tests all attribute pairs in one parallel merge pass.
- Good at: exactness; the standard baseline. A secondary mirror reports about 20 minutes for 2 GB and about 4 hours for 21 GB [S].
- Fails: needs one open sorted stream per attribute, so it is bounded by open-file limits (BINDER's abstract says its own scalability is not bounded by file handles or memory) [A]. Exact only, so one dirty value kills a true FK. Returns every IND with no ranking.
- Confidence: none; output is boolean.
- Links: [DBLP record](https://dblp.dagstuhl.de/rec/conf/icde/BauckmannLNT07.html), [HPI PDF](https://hpi.de/oldsite/fileadmin/user_upload/fachgebiete/naumann/publications/PDFs/2007_bauckmann_efficiently.pdf).

**BINDER** (Papenbrock, Kruse, Quiané-Ruiz, Naumann, "Divide & Conquer-based Inclusion Dependency Discovery", PVLDB 8(7), 2015) [A]
- Does: exact unary and n-ary IND discovery. Partitions data into buckets that fit memory and checks them successively.
- Good at: scale. Claims up to 26x faster than SPIDER and more than 2500x faster than MIND.
- Fails: still exact and unranked. The n-ary search space is still exponential.
- Link: [paper PDF](https://hpi.de/oldsite/fileadmin/user_upload/fachgebiete/naumann/publications/PDFs/2015_papenbrock_divide.pdf).

**MIND** (De Marchi, Lopes, Petit, "Unary and n-ary inclusion dependency discovery in relational databases", J. Intell. Inf. Syst. 32(1), 2009) [A]
- Does: unary INDs from an inverted index, then levelwise (Apriori-style) n-ary search. Also treats approximate INDs.
- Fails: the levelwise n-ary search is slow (BINDER reports 2500x speedup over it).
- Link: [LIRIS PDF](https://liris.cnrs.fr/Documents/Liris-3034.pdf).

**FAIDA** (Kruse, Papenbrock, et al., "Fast Approximate Discovery of Inclusion Dependencies", BTW 2017) [A]
- Does: approximate n-ary IND discovery using sampled and probabilistic structures.
- Good at: n-ary scale. Authors say it finds all INDs, with a low probability of false positives from the approximation.
- Fails: false positives possible by design. A secondary survey reports 5 to 6x speedup over BINDER [S].
- Link: [GI digital library](https://dl.gi.de/items/5a813877-a923-4236-95cc-d08ba2c9752a/full).

**Comparison study** (Dürsch et al., "Inclusion Dependency Discovery: An Experimental Evaluation of Thirteen Algorithms", CIKM 2019) [P, abstract and introduction]
- Re-implements 13 IND algorithms. States IND discovery is NP-hard and W[3]-complete, and that even the fastest algorithms take hours or days on multi-GB data. Its purpose is to show where each algorithm works and where it fails.
- Links: [PDF](https://hpi.de/oldsite/fileadmin/user_upload/fachgebiete/naumann/publications/PDFs/2019_duersch_inclusion.pdf), [DOI](https://doi.org/10.1145/3357384.3357916).

### Unique column combination discovery (PK candidates)

**DUCC** (Heise, Quiané-Ruiz, Abedjan, Jentzsch, Naumann, "Scalable Discovery of Unique Column Combinations", PVLDB 7(4), 2013/14) [A]
- Does: all minimal UCCs. Random-walk lattice traversal with row-based pruning. Reports up to 2.8 orders of magnitude faster than Gordian and 2.6 than HCA.
- Link: [PDF](https://hpi.de/oldsite/fileadmin/user_upload/fachgebiete/naumann/publications/PDFs/2013_heise_scalable.pdf).

**HyUCC** (Papenbrock, Naumann, "A Hybrid Approach for Efficient Unique Column Combination Discovery", BTW 2017) [A]
- Does: hybrid of sampling-based approximation and validation, same design as the FD algorithm HyFD. Authors report it outperforms prior approaches.
- Link: [PDF](https://hpi.de/oldsite/fileadmin/user_upload/fachgebiete/naumann/publications/PDFs/2017_papenbrock_a.pdf).

Shared weakness [P, HoPF related work]: UCC discovery returns hundreds or thousands of UCCs even in tables with tens of columns, and only one is the real PK. UCCs say nothing about intent. Gordian is the earlier UCC algorithm Zhang et al. suggest for computing PKs.

### Frameworks: Metanome and Desbordante

**Metanome** (HPI and QCRI) [A]
- Java platform with a web UI and REST backend (Apache-2.0), plus a separate `metanome-algorithms` repo (Apache-2.0) holding SPIDER, BINDER, FAIDA, SINDY, DUCC, HyUCC, many FD algorithms (TANE, FUN, HyFD, Pyro and others), order dependencies, conditional FDs and denial-constraint finders.
- Good at: reference implementations and a common plug-in interface.
- Fails for our purpose: outputs raw dependencies with no key semantics, no ranking, no snapshot or graph model. Java plus a standalone UI is a poor fit for a Python, local-first product. Useful as a source of ground truth and cross-checking, not as a competitor.
- Links: [project page](https://hpi.de/naumann/projects/data-profiling-and-analytics/metanome-data-profiling.html), [Metanome repo](https://github.com/HPI-Information-Systems/Metanome), [algorithms repo](https://github.com/HPI-Information-Systems/metanome-algorithms).

**Desbordante** [A]
- Open-source C++ engine with a Python API (pandas DataFrames) and CLI. Supports exact and approximate INDs, exact and approximate UCCs, and many FD variants. Licence is AGPL v3, which matters if we consider linking it.
- Its README says patterns can help recover PKs and FKs but documents no key or FK ranking or scoring.
- Links: [repo](https://github.com/Desbordante/desbordante-core), [PyPI](https://pypi.org/project/desbordante/).

### Foreign key ranking and classification

**Rostin, Albrecht, Bauckmann, Naumann, Leser, "A Machine Learning Approach to Foreign Key Discovery", WebDB 2009** [P]
- Does: computes all unary INDs with SPIDER, then classifies each IND as FK or "spurious IND" with a supervised model (WEKA: J48, Naive Bayes, SVM, decision tables).
- Ten features: DistinctDependentValues (F1), Coverage (F2), DependentAndReferenced (F3), MultiDependent (F4), MultiReferenced (F5), ColumnName similarity (F6), ValueLengthDiff (F7), OutOfRange (F8), TypicalNameSuffix (F9), TableSizeRatio (F10). F2, F6, F7 and F8 were the most selective. Most are cheap SQL counts or metadata.
- Results: six databases (UniProt, Filmdienst, SCOP, TPC-H, MSD and others). Worst cross-validation F-measure was 0.71. J48 trained only on other databases reached F about 0.78; adding a small sample of the target database lifted it to about 0.99. So transfer to an unseen schema is weak without in-domain labels.
- Fails: unary only. Per HoPF's reading, it misclassifies transitive FKs and one-to-one (PK-to-PK) relationships. Its own error analysis flags small tables and OutOfRange misfires.
- Confidence: a classifier label, not an explained probability. Needs labelled training schemas.
- Link: [PDF](https://hpi.de/oldsite/fileadmin/user_upload/fachgebiete/naumann/publications/2009/WebDB09_crc.pdf).

**Zhang, Hadjieleftheriou, Ooi, Procopiuc, Srivastava, "On Multi-Column Foreign Key Discovery", PVLDB 3(1), 2010** [P]
- Does: single and multi-column FKs. Starts from inclusion, then applies a "Randomness" rule: FK values should look like a uniform random sample of the PK values. Measured by normalized earth-mover distance (EMD) over quantile histograms, approximated in two passes (multi-column bottom-k sketch). Candidates are ranked by increasing normalized EMD. Column-name similarity can be added as another rule.
- Results: TPC-H, TPC-E, Wikipedia, IMDB. Best answer set for TPC-H was the top 25%. A 10 GB TPC-H instance runs in under 2.5 hours. On TPC-H F is 0.95 without column names and 1.0 with them; the authors note the earlier J48 result (0.95) leans on name matching, making TPC-H "an easy target".
- Fails: assumes single and multi-column PKs are already known (from the schema, or computed with Gordian). Returns a ranking, so the user must pick a cut-off (the "sweet spot" differs per dataset). TPC-E column names are table-name abbreviations, which defeats naive name similarity. Reported accuracy on TPC-E was misleading because the gold standard missed valid constraints, so the authors extended it.
- Links: [VLDB copy](https://www.vldb.org/pvldb/vol3/R72.pdf), [NUS copy](https://www.comp.nus.edu.sg/~ooibc/vldb10-pkfk.pdf).

**HoPF: Jiang and Naumann, "Holistic primary key and foreign key detection", J. Intell. Inf. Syst. 54, 2020 (DOI 10.1007/s10844-019-00562-z)** [P]
- Does: takes exact minimal UCCs and exact INDs (unary and n-ary) as input and picks the PK set and FK set together, since PK and FK choices constrain each other.
- PK features: cardinality score (1/|X| for UCC column set X, penalising wide keys), plus value-length, data-type and column-name/position hints from Papenbrock and Naumann's normalization work.
- FK features: fuzzy token-based name similarity between (table, column) labels on both sides (Chaudhuri et al. rare-token weighting, asymmetric), and a data-distribution score using 20-bucket histograms compared with the Bhattacharyya coefficient (a cheaper replacement for EMD).
- Pruning: RHS of an FK must be a UCC; PK-subset-of-PK filtering; PK "cliff" pruning on score gaps; each FK references only one PK; transitive FK handling.
- Results: TPC-H, TPC-E, AdventureWorksDW, SCOP, MusicBrainz (236,151 INDs on MusicBrainz). Abstract reports on average 88% of PKs and 91% of FKs retrieved; it emphasises recall because users can more easily delete false positives than find missed keys. Compared with two baselines that need PKs given.
- Fails (stated in the paper): a three-column PK in TPC-E (Financial) lost to spurious unary UCCs; a MusicBrainz FK (`artist_type.parent` to `artist_type.id`) is missed; input is exact UCCs and INDs only (the paper notes approximate algorithms exist but does not use them); n-ary distribution scoring averages per-column scores.
- Related: it reviews Chen et al. 2014 (heuristic features plus pruning, but at most one FK per table pair) as the closest prior work. I could not verify Chen et al.'s title or venue from a primary source.
- Confidence: summed heuristic scores with pruning, not calibrated probabilities. I found no official public code repository for HoPF.
- Links: [author PDF](https://hpi.de/oldsite/fileadmin/user_upload/fachgebiete/naumann/publications/PDFs/2020_jiang_holistic.pdf), [DOI](https://doi.org/10.1007/s10844-019-00562-z).

**Background survey:** Abedjan, Golab, Naumann, "Profiling relational data: a survey", VLDB Journal 24(4), 2015 [A]. Classifies profiling tasks and reviews research and industry tools. [DOI](https://doi.org/10.1007/s00778-015-0389-y), [author manuscript](https://dspace.mit.edu/handle/1721.1/106176).

### Tools and products

| Tool | What it does for relationships | Source |
|---|---|---|
| SchemaSpy | Draws "implied" relationships when a column's name, type and size match another table's primary key; supplemental XML adds or excludes. Naming must match closely (the Rails option assumes `id` and `<singular>_id`). | [A] [docs](https://schemaspy.readthedocs.io/en/latest/features.html) |
| SchemaCrawler | "Weak associations": inferred associations without declared FKs. Off by default. Naming rules not verified. | [S] [GitHub discussion](https://www.github.com/schemacrawler/SchemaCrawler/discussions/818) |
| Power BI Desktop | Tries to detect and create relationships at load time; manual Autodetect action exists. Heuristics not documented in the article read. | [A] [Microsoft Learn](https://learn.microsoft.com/en-gb/power-BI/transform-model/desktop-create-and-manage-relationships) |
| Oracle SQL Developer Web | "Implied Foreign Keys" dialog. Details not read. | [S] [docs](https://docs.oracle.com/en/database/oracle/sql-developer-web/21.4/sdweb/implied-foreign-keys.html) |
| Informatica Data Quality / Developer | Enterprise discovery runs column profiling, primary key inference, then a foreign-key profile across sources; users approve, reject and reset relationships. Pages returned HTTP 403, so thresholds and scoring were not read. | [S] [doc listing](https://docs.informatica.com/data-engineering/common-content-for-data-engineering/10-2-2/data-discovery-guide/data-discovery-with-informatica-developer/enterprise-discovery-in-informatica-developer/profile-options-for-enterprise-discovery/auto-curation-parameters-for-foreign-key-inference.html) |
| IBM Watson Knowledge Catalog | Primary key analysis for single or compound keys. | [S] [docs](https://www.ibm.com/docs/SSQNUZ_4.7.x/wsj/curation/identify-primary-keys.html) |
| Talend Data Catalog | Harvests relationships already defined in imported metadata (no inference found). | [S] [docs](https://help.qlik.com/talend/en-US/talend-data-catalog/8.1/Content/user-guide/analyze/relationships.htm) |

Not covered: Collibra, Alation, Microsoft Purview, DataHub, OpenMetadata. I found no documentation of key inference for them either way, so this is not a claim that they lack it.

## Gap and implications for Schema Archaeologist

**What the literature leaves open (observed):**
1. No ready-to-use, local, Python/SQL-native implementation of a HoPF-style pipeline. Reference code is Java (Metanome) or C++ (Desbordante, AGPL) and works on files or DataFrames, not live PostgreSQL/SQLite. No public HoPF code was found.
2. Scores are not explained to the user. Rostin yields a label, Zhang a rank plus a cut-off, HoPF a sum. None presents per-feature evidence as a first-class output (for example coverage 100%, name similarity 0.82, distribution score 0.91, rival candidates and why they lost).
3. Confidence is not calibrated. In the evaluation sections I read, none reports calibration (does a score of 0.8 turn out right 80% of the time?). This is my reading, not a claim any paper makes.
4. Hard cases are admitted rather than solved: PK-to-PK / one-to-one, transitive FKs, self-references, composite keys swamped by spurious unary UCCs, dirty (approximate) inclusion.
5. Evaluation uses a handful of benchmarks (TPC-H, TPC-E, AdventureWorks, SCOP, MusicBrainz) and is hard for third parties to rerun.

**Implications for design (recommendations):**
- Do not reinvent exact discovery. Use SQL pushdown for unary IND and uniqueness checks on PostgreSQL and SQLite (anti-joins, `COUNT(DISTINCT)`), with sampling and cheap rejects first. Use Metanome or Desbordante only as a test oracle on small schemas; AGPL (Desbordante) and Java (Metanome) argue against embedding.
- Build the product around scored, evidence-carrying candidates: HoPF's PK and FK features (cardinality, name similarity, histogram distribution) plus Rostin's cheap ones (coverage, length diff, table size ratio), kept as separate named signals rather than one collapsed number.
- Add approximate inclusion (containment ratio under a tolerance) so dirty production data does not hide true FKs.
- Choose PKs and FKs jointly as HoPF does, but record rejected alternatives and why.
- Handle the documented failure cases explicitly (PK-to-PK, transitive, self-reference, small tables, low-cardinality coincidental overlap) and surface them as flagged suspicious structures, which fits the module scope.
- Make the evaluation suite the portfolio centrepiece: versioned benchmark schemas with ground truth (ticket 004), precision/recall at fixed thresholds, a reliability (calibration) plot, and a per-feature ablation. This satisfies CLAUDE.md rule 6 and addresses gaps 3 and 5.
- No LLM is needed for any of this (rule 11). An LLM may later narrate the evidence but must never set the score.

**Risks and open questions:**
- Calibration needs labelled schemas. Public ones with known FKs are few, and tuning features on the same schemas used to evaluate leaks.
- Exact n-ary IND discovery is NP-hard, so an MVP should do unary FKs, plus composite FKs only where the candidate PK is composite.
- SPIDER, BINDER, MIND, FAIDA, DUCC and HyUCC were read through abstracts or search summaries only, and Informatica thresholds were not retrievable. Verify numbers before quoting them.
