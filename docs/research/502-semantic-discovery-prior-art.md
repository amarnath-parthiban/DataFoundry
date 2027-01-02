# Prior art for inferring business entities, column meaning and sensitive columns (ticket 502)

Researched on 2027-01-01 for the DataFoundry 2.0 map (ticket 500). Nothing was downloaded or installed. Figures come from abstracts, project pages and HTML papers read that day. Two PDFs (Yang et al. 2009, Schuyler) could not be decoded, so their numbers are **unverified**. Tickets 513, 514 and 518 decide; this note only recommends.

## Answer

No published method reliably names business entities, column meaning or sensitive columns on a schema it has not seen, from names and statistics alone. The evidence splits three ways:

- **Value-based methods** (Sherlock, Sato, Presidio) score well on their own benchmarks. Their authors flag out-of-distribution transfer as open. Where transfer was measured, it was weak. They need values, which `analyze --no-values` does not store.
- **Name-only methods** have almost no published accuracy. I found no study of a small local model given only column headers. This gap must be measured by DataFoundry, not borrowed.
- **Entity grouping** has 2009-era structural methods and recent LLM demos. I found no benchmark of LLM grouping on unseen schemas.

So: build deterministic, name-and-structure baselines first (rule 11), add a local model as an optional second opinion, and measure both on sealed schemas the builder has not looked at.

## Recommendations

**For 513 (entities and meaning)**

- Entities: start from what DataFoundry already has. Keys, Relationships and Roles (ticket 016) give a graph. Group tables by connected components of strong Relationships, with junction and lookup tables attached to the entity they serve. This is the structural idea behind Yang et al. (table importance plus table similarity, then clustering).
- Meaning: use a closed label list (schema.org or DBpedia style) and match column names, types and neighbour names to it with rules and a dictionary. A model, if used, must choose from the list and abstain otherwise (ArcheType remaps free text to a label set; Korini and Bizer narrow the list to the table's entity class first).
- Every claim is a Finding with Evidence; a model's answer is kept only if it passes checks (ADR 0014). Store the claim as inferred, never as stated.
- Give each claim a "needs values" flag. With `--no-values`, claims that used values must not be produced.

**For 514 (sensitive columns)**

- Two tiers. Tier 1, names only: a dictionary and pattern list over column names, table names and declared types, working under `--no-values`. Tier 2, values: Presidio recognizers on a sample, only when the user allows reading values.
- Report a sensitive flag as a candidate with a reason (matched name, matched pattern), never as a guarantee. Presidio's own docs say it cannot guarantee finding all sensitive data.
- Do not depend on `presidio-structured` for names: its docs list sensitive column-name detection as future work.

**For 518 (evaluation)**

- Three test sets, one per task, each with a **sealed holdout of whole schemas**. Report in-benchmark and unseen-schema numbers in separate columns, never pooled (ticket 016 did this for Roles: 28 of 33 in-sample, 19 for the classifier out of sample).
- Metrics: entities, pairwise precision and recall of table grouping (same-entity pairs) plus adjusted Rand index; meaning, accuracy and macro-F1 over the label list, with abstention counted separately; sensitive, recall first (a miss is the costly error), then precision, per column, in each tier.
- Baselines: the existing name-only role rules; a single-table-per-entity split; a name-dictionary. A method must beat these to ship.
- Label hygiene: hand-check a sample of gold labels. Benchmark labels built by matching headers (below) are not ground truth for a headers-only method: it would be scored against its own input.
- Record model, digest, latency and failure class (rule 6).

## Task 1: business entities

- **Structural summarization.** Yang, Procopiuc and Srivastava (PVLDB 2009) summarize a relational schema by scoring table importance with an entropy-weighted random walk, measuring table similarity, and clustering. Catalogue summaries say it beats earlier XML-schema methods on table similarity and clustering. Dataset, sizes and numbers: **unverified** (PDF not readable). Their own benchmark only; no unseen-schema result seen.
- **LLM-based.** A GPT-4o prompt grouped ten AdventureWorks-like tables into five labelled groups in the Columbo paper (arXiv 2508.09403); this is an example, not a measurement. Schuyler (PVLDB 19) is a self-supervised table-clustering system with ground-truth clusters; its numbers and whether it names or values are **unverified**. EmSI (2605.23105) and ConStruM (2601.20482) cluster table summaries in embedding space; I read only search snippets, so accuracy is **unverified**.
- **Unseen schemas:** no benchmark found. **Cost at $0:** structural methods run in seconds on CPU; embeddings need a small local model (download needs a maintainer yes). **Names and statistics only:** the structural method needs only keys and references, so yes. LLM grouping needs names plus short summaries; values not required but untested.
- **Labelled data:** none found with a licence that fits. DataFoundry's own six benchmark databases (AdventureWorks, employees and others) can be hand-labelled, as ticket 016 did.

## Task 2: column meaning

- **Sherlock** (KDD 2019): 78 DBpedia types, 686,765 VizNet columns, support-weighted F1 0.89. It uses 1,588 features of the **values**. Labels came from matching headers to the types. Own benchmark.
- **Sato** (VLDB 2020): adds table context (topic model plus structured prediction). Support-weighted F1 0.925, macro F1 0.735 on the same corpus. The authors note weak results on rare types. Own benchmark.
- **Out of corpus.** GitTables (Hulsebos et al.) trained Sherlock on its corpus, repeated the experiment on VizNet, and concluded models trained on web tables alone may not carry beyond the web. Exact drop: **unverified** (table not read). The Sherlock paper itself lists out-of-distribution behaviour as open.
- **SOTAB** (Web Data Commons): 59,548 tables, 162,351 columns, 91 schema.org types, **no headers**. Micro-F1 on its test set: Random Forest 58.58, TURL 78.96, DODUO 84.82. Training and test share a distribution, so these are benchmark numbers. Licence: not stated on the page; **unverified**.
- **LLM annotation.** Korini and Bizer (2023): ChatGPT reaches F1 above 85% zero- and one-shot on a SOTAB subset using a two-step pipeline; fine-tuned RoBERTa needed 300 examples for a similar score. Paid API; not local. Their 2025 follow-up (2503.02718) reports label-definition refinement adds about 3.9% F1 on average, OpenAI models only.
- **ArcheType** (PVLDB 2024), open models, zero-shot weighted micro-F1: UL2 and T5 score 60.9 and 62.5 on SOTAB-27 with rule remapping (GPT 66.0), and 35.8 and 29.2 on AmstrTables (GPT 27.2). The open models are close to the paid one, and scores drop sharply on the harder new set. The authors tuned prompt style, label filters and rules per dataset, so "zero-shot" is looser than it sounds. All use sampled values.
- **Names only:** I found no evaluation of header-only semantic typing with a small local model. ZTab (2603.11436) works from schemas and a class list but trains on generated values; its numbers were not read. Treat header-only accuracy as **unknown**.
- **Cost at $0:** Sherlock-style features need a GPU-free trainer but values; T5 and UL2 run locally with a download. Rules and dictionaries cost nothing.

## Task 3: sensitive columns

- **Presidio** (MIT): recognizers built from NER, regular expressions, rules, checksums and context. It works on text, and `presidio-structured` runs the analyzer on **values** and maps the column to the most common or highest-confidence entity. Column-name detection is listed as future work. The docs warn it cannot guarantee finding everything.
- **Published error rates.** `presidio-research` (MIT) supplies evaluation tooling and synthetic data (names from Fake Name Generator, CC BY-SA 3.0 US) but states no error rates.
  - A 2025 structured-data study (arXiv 2506.22305) on DeSSI, Kaggle, OpenML and MIMIC-Demo-Ext found average macro F1 of 0.608 for Presidio, 0.643 for CASSED and 0.865 for GPT-4o (column name, other column names, up to ten values). Presidio's analyzer beat its structured module. GPT-4o is a paid, online model; no local LLM was tested. DeSSI is synthetic, so on-schema-realistic performance is unknown. Licences of Kaggle and OpenML sets were not stated; MIMIC-Demo-Ext is ODbL.
  - PIIBench (arXiv 2604.15776) reports Presidio best of eight systems at F1 0.1385 on a hard, text-oriented benchmark. Read from a search snippet only; **unverified**.
  - Capital One (arXiv 2012.09597) evaluated column-wise prediction on financial data; numbers not read.
- **Names and statistics only:** no published error rate. Two patents describe scoring columns on name and metadata; they are claims, not evaluations.
- **Cost at $0:** Presidio runs on CPU with spaCy models (a download, needs a maintainer yes). Name dictionaries cost nothing.

## Unverified

Yang et al. 2009 experiments; Schuyler, EmSI, ConStruM and PIIBench numbers; GitTables cross-corpus drop and licence; SOTAB and ArcheType dataset licences; any header-only accuracy; any unseen-schema result for entity grouping. Nothing above was filled from memory.

## Sources (read 2027-01-01)

- Sherlock: <https://arxiv.org/abs/1905.10688>
- Sato: <https://arxiv.org/abs/1911.06311>
- Korini and Bizer 2023: <https://arxiv.org/abs/2306.00745>; 2025: <https://arxiv.org/abs/2503.02718>
- ArcheType: <https://arxiv.org/abs/2310.18208>, <https://arxiv.org/html/2310.18208v3>
- SOTAB: <https://webdatacommons.org/structureddata/sotab/>
- GitTables: <https://arxiv.org/abs/2106.07258>, <https://zenodo.org/records/5706316>
- ZTab: <https://arxiv.org/abs/2603.11436>
- Yang et al. 2009: <https://www.vldb.org/pvldb/volumes/2/paper/Summarizing%20Relational%20Databases>
- Schuyler: <https://www.vldb.org/pvldb/vol19/p657-laskowski.pdf>
- Columbo: <https://arxiv.org/abs/2508.09403>; EmSI: <https://arxiv.org/abs/2605.23105>; ConStruM: <https://arxiv.org/abs/2601.20482>
- Presidio: <https://presidio.dataprivacystack.org/>, <https://presidio.dataprivacystack.org/structured/>, <https://github.com/microsoft/presidio>
- presidio-research: <https://github.com/microsoft/presidio-research>
- Personal data in structured datasets: <https://arxiv.org/abs/2506.22305>
- PIIBench: <https://arxiv.org/abs/2604.15776>; Capital One: <https://arxiv.org/abs/2012.09597>
