# Prior art for root-cause ranking (wayfinder ticket 202)

All sources accessed 2026-12-02. Each claim names the page that owns it. Where a page was only an abstract, the claim is limited to the abstract. "Not found" means the source did not say, not that the tool lacks it.

## 1. Data observability tools

### Monte Carlo

- Grouping is rule-based and time-windowed. Table-monitor alerts group by monitor, or by schema within a 5-hour window. Legacy alerts group by schema within 5 hours, or across schemas when lineage connects the tables within the window. dbt alerts group by dbt run unless the user opted into grouping repeated errors. Operational alerts (freshness, volume stopped, dbt and Airflow failures) group only with operational alerts. Data alerts group only with data alerts. Source: https://docs.getmontecarlo.com/docs/interacting-with-incidents
- Cause pointers on an alert are advisory, not a ranking: a chart of the deviation against the normal pattern, "correlation" and "query" insights ("automated findings ... to facilitate the discovery of the root cause"), a link to the dbt model, and a downstream impact list (BI reports and users). Same source. The impact list shows scope, not cause.
- The newer troubleshooting agent ("Bayes") works through "hundreds of hypotheses" in three families: data changes (e.g. upstream row counts), system failures (Airflow, dbt, Databricks), code changes (modified queries, recent pull requests). It uses metadata, query logs and monitor metrics to rule hypotheses in or out, and traverses lineage automatically. The page gives no confidence score and does not describe how verification works. Source: https://docs.getmontecarlo.com/docs/troubleshooting-agent
- Practitioner framing: most data problems come from a change in the input data, a change in transformation logic, or an operational failure. Source: https://montecarlodata.com/the-data-engineers-guide-to-root-cause-analysis (seen only through a search snippet; vendor blog, not a primary technical source).

### Elementary

- Every failed test, monitor or asset run opens an incident. With auto-merge rules enabled, related failures group into one incident. Incidents can be merged by hand or by an AI agent suggestion, and a wrong merge can be detached per monitor. An incident resolves when all its monitors pass. The merge criteria are on a separate page that was not read. Sources: https://docs.elementary-data.com/cloud/features/alerts-and-incidents/incidents and https://docs.elementary-data.com/cloud/features/alerts-and-incidents/incident-management
- Cause pointers: a lineage tab (upstream and downstream graph of the incident's assets, left for the reader to interpret), a timeline tab (status changes, alerts), and "Investigate with AI", which examines code changes, execution history and lineage to "identify the root cause and propose a fix". The page does not say that upstream failures are linked automatically.

### Datafold

- Datafold's documentation index lists column-level lineage, data diff and impact analysis, and no root-cause page. Source: https://docs.datafold.com/llms.txt
- Column-level lineage is used manually: work upstream from the affected column to "pinpoint the origins of data validation issues", follow it downstream for impact, and view the column's SQL and 7-day read and write usage. Source: https://docs.datafold.com/classic/data-explorer/lineage.md
- Datafold is a change-impact tool (what does this change break), not an incident-grouping or cause-ranking tool.

### What the vendors do, in short

- Grouping is heuristic: same schema, same run, same lineage neighbourhood, within a time window. It is never evaluated publicly.
- Root cause is shown as navigable evidence (lineage, timeline, charts, linked code changes) and, recently, an LLM agent. I found no published accuracy, benchmark or ground truth for any of the three products' cause pointers.
- Separating root cause from symptom is left to the user reading lineage, or to the agent. The only structural rule visible in the docs is "alerts of different kinds do not group" (Monte Carlo).

## 2. RCA research

### Methods

All the benchmarked methods were built for microservice metrics, logs and traces. I found no peer-reviewed paper on root-cause ranking for data pipelines; searching returned vendor blogs and patents (see section 5). The nearest patent text describes comparing the lineage graph before and after a data quality issue to find a modified, missing or new job as candidate cause (https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10776740).

| Family | Examples | Idea | Source |
| --- | --- | --- | --- |
| Anomaly timing and scoring, no graph | NSigma, BARO | Score each metric's deviation in the failure window; rank by score. BARO adds multivariate Bayesian online change-point detection and a nonparametric hypothesis test that tolerates detection errors. | https://arxiv.org/abs/2405.09330 |
| Causal graph then rank | CIRCA | Build a causal Bayesian network from system architecture knowledge and causal assumptions. A variable is a root-cause indicator if its distribution, conditioned on its parents, changed ("intervention recognition"). Unsupervised. Reports +25% top-1 recall over the best baseline on a real dataset. | https://arxiv.org/abs/2206.05871 |
| Causal discovery | RCD (NeurIPS 2022), PC and FCI based walks | Treat the failure as an intervention on the root cause; learn only the part of the graph near it, hierarchically. | https://proceedings.neurips.cc/paper_files/paper/2022/hash/c9fcd02e6445c7dfbad6986abee53d0d-Abstract.html |
| Graph walk | PageRank and random-walk variants over a learned or given graph | Walk from the symptom along edges, rank by visits. | listed in https://github.com/phamquiluan/RCAEval |
| Trace-based | TraceRCA, MicroRank | Compare failing and healthy traces. | same |

### Empirical comparison (ASE 2024)

Pham, Ha and Zhang evaluated 9 causal discovery methods and 21 causal-inference RCA methods on 6 synthetic and 4 real datasets. Source: https://arxiv.org/html/2408.13729v1 (the last 7,335 characters were not read).

- "No method stands out in all situations." CausalRCA, RCD, CIRCA, NSigma and BARO were generally strongest.
- BARO scored 0.66 to 0.96 on Train Ticket with an accurate failure time, against about 0.06 to 0.08 for a random baseline.
- Causal discovery was weak: F1 0.1 to 0.54, edge direction estimation a consistent weakness, sharp drops at 50 nodes.
- Cost: NSigma and BARO about 0.01 s per case. CausalRCA 1,326 s on Train Ticket. Some discovery methods more than an hour per case on 10 nodes.
- Many PC, FCI, Granger, LiNGAM, fGES and NTLR methods paired with PageRank or random walk were no better than, or only slightly better than, the random baseline. The simple NSigma z-score was competitive with the complex methods.
- Synthetic benchmark results did not predict real-system results.
- CIRCA and NSigma degraded sharply when the failure time was 60 seconds off. RCD, ε-Diagnosis and BARO were more robust. The authors did not test real anomaly detectors and recommend doing so.

### Benchmarks with injected faults

- RCAEval (735 cases, three systems: Online Boutique with 12 services, Sock Shop 15, Train Ticket 64). RE1 has 375 metrics-only cases with five fault types (CPU, MEM, DISK, DELAY, LOSS). RE2 has 270 cases with metrics, logs and traces and six fault types (adds SOCKET). RE3 has 90 cases with code-level faults. 15 reproducible baselines. Sources: https://arxiv.org/html/2412.17015 and https://github.com/phamquiluan/RCAEval (MIT licence for the authors' code and data; some bundled baselines have other licences, and CausalRCA and RUN list none).
- Ground truth: an annotated root-cause service and a root-cause indicator (a resource metric for CPU, MEM and DISK; a latency metric for DELAY; a failed-request or error metric for LOSS; a stack trace for code faults). The repository's agent task view anonymises case IDs and keeps labels in a separate answers file. Source: the repository README above.
- Fault injection means the label is known by construction, so the benchmark avoids labeller bias, but cases are single-fault and the systems are demo microservice apps.
- Noted inconsistency: the paper's text says CIRCA and RCD are best, but its own table shows TraceRCA and BARO scoring higher (read via a summarising fetch of the HTML paper; verify against the PDF before quoting).
- OpenRCA (335 failures, three enterprise systems named Telecom, Bank and Market, over 68 GB of logs, metrics and traces; ICLR 2025). Aimed at LLMs. See section 4. Sources: https://microsoft.github.io/OpenRCA, https://github.com/microsoft/OpenRCA, ICLR proceedings PDF https://proceedings.iclr.cc/paper_files/paper/2025/file/d29b8d53678015079e1d245c023e49d2-Paper-Conference.pdf

### Metrics

- AC@k: per case, the fraction of true root causes found in the top k, with the denominator min(k, number of true causes); then averaged over cases. Avg@k: mean of AC@1 to AC@k. With one true root cause per case, AC@k is plain top-k recall. Source: https://arxiv.org/html/2412.17015
- RCAEval's code also reports a chance-level floor (`Chance@5`, `Lift@5`) and a retrieval/rerank breakdown (`Retrieval@K`, `Rerank@1`), plus speed. Source: repository README. Reporting lift over chance matters on small systems: with 12 services, a random top-5 already hits about 40%.
- OpenRCA scores a case 1 only if every requested element (time within one minute, component, reason) matches, else 0. The prompt lists all valid components and reasons so wording cannot cause a mismatch. It reports "Correct" and "Partial". Source: OpenRCA PDF, evaluation section.

### How each family separates cause from symptom

- Anomaly-score methods do not, by themselves. The most anomalous metric can be a victim. Timing (earliest deviation) and a dependency graph are what separate them.
- CIRCA and RCD use graph direction: a cause is a node whose behaviour changed given its parents, so a downstream node that changed only because its parent changed is not flagged. This depends on a correct graph, and learned graphs were poor in the ASE study. CIRCA's graph comes from known system architecture. That is the closest analogue to a known pipeline DAG or OpenLineage graph.
- Trace methods use failing versus healthy paths.
- OpenRCA's authors report that failure propagation (one fault spreading to many components) is what breaks LLM agents; the cases the best model solved with short reasoning were those without significant propagation (OpenRCA PDF, section 5).

## 3. Incident grouping research

I did not find research on grouping alerts into incidents beyond the vendors' rules. RCACopilot (Microsoft) matches an incoming incident to a handler by alert type, collects diagnostic data, then has an LLM predict a root-cause category and write an explanation; reported accuracy up to 0.766 on a year of Microsoft incidents (abstract only: https://arxiv.org/abs/2305.15778).

## 4. LLM as investigator

| System | What the LLM does | How claims are checked | Evaluation |
| --- | --- | --- | --- |
| RCAgent (Alibaba Flink) https://arxiv.org/abs/2310.16340 (full text via https://arxiv.org/html/2310.16340) | ReAct-style controller emitting JSON actions over tools that query logs, an advisor history database and code repos, plus LLM "expert" sub-agents for code and logs. | Malformed JSON is regenerated. A log analysis is kept only if its cited evidence fuzzy-matches the log chunk; unsupported analyses are discarded. Duplicate or too-early calls are flagged. Self-consistency over trajectories (default 10 samples) aggregates the answer. Large observations are shown truncated, keyed by hash. | 161 class-balanced Flink jobs annotated by SREs (root cause, solution, evidence, responsibility). METEOR, embedding and BLEURT-style scores, a GPT-4 judge, and a small human rating. Root-cause METEOR 6.44 (ReAct) to 15.15 (RCAgent) to 16.49 (with self-consistency). Human helpfulness 2.92 of 5 for the best variant. One platform, one 13B model; labels derived from a rule system then proofread. These weaknesses are my reading, not the authors' claims. |
| ReAct agent with retrieval, Microsoft https://arxiv.org/abs/2403.04123 | Gathers extra diagnostics with retrieval tools during cloud-incident RCA. | Abstract only: reports "highly increased factual accuracy" over baselines. | Out-of-distribution Microsoft production incidents. No metrics on the page read. |
| RCACopilot https://arxiv.org/abs/2305.15778 | Predicts a root-cause category and writes the narrative from collected data. | Not described in the abstract. | Accuracy up to 0.766. |
| OpenRCA RCA-agent https://github.com/microsoft/OpenRCA | LLM writes Python to query telemetry in a sandbox (fresh Docker container, no network, read-only telemetry). The LLM never reads the raw data. | Exact match against the label; candidate components and reasons are fixed in the prompt. | Best model (Claude 3.5 Sonnet) solved 11.34% of 335 cases with the agent. Accuracy at least halves as the number of required elements goes from one to three. Models that cannot recover from failed code execution do worst as agents. |
| Monte Carlo Bayes and Elementary AI triage (section 1) | Generates and prunes hypotheses over lineage, code changes and run history. | Not documented. | Not published. |

Common pattern: the LLM chooses what to look at and writes the explanation. The checking that exists is structural (evidence must be present in retrieved data, outputs must parse, fixed answer vocabulary, sampled agreement), not a verification that the claim is true. Evaluation of free text is weak (n-gram scores, LLM judges); only OpenRCA uses exact-match labels, and there frontier LLM agents score about 11%.

## 5. Gaps and caveats

- No public benchmark with injected faults exists for data pipelines that I could find. RCAEval and OpenRCA are microservice telemetry. A pipeline benchmark would have to be built (inject faults into a pipeline, record the label by construction), and its size is a scoping cost.
- No peer-reviewed data-pipeline RCA method was found. Patents and vendor blogs exist but are not primary research.
- Vendor products publish no accuracy numbers.
- Not read: Elementary's merge-rule page, Datafold's data diff pages, the last 7,335 characters of the ASE 2024 paper, the full RCAEval paper tables (only a summarising fetch of the HTML), the OpenLineage run-cycle page (the error-message facet holds message, stack trace and language: https://openlineage.io/docs/spec/facets/run-facets/error_message).

## 6. What bears on scoping a local, evidence-backed ranker

1. Start with a deterministic ranker: earliest-deviation timing plus a lineage graph, with an n-sigma style anomaly score. It is cheap (about 0.01 s per case in the ASE study) and was competitive with complex causal methods, which often did no better than random.
2. Do not build causal discovery. It was weak on graphs of 50 nodes and costly, and pipeline lineage already gives the graph. CIRCA's use of a known architecture is the model to copy.
3. Cause versus symptom is a graph-direction and timing rule: a node is a cause candidate if it deviated before, and not merely because of, its upstream nodes.
4. Report AC@1, AC@3 and AC@5 (or Avg@k) with the chance floor and lift, as RCAEval does, so a small pipeline does not flatter the result.
5. Failure timing errors hurt: some methods lost accuracy sharply at 60 seconds' error. Evaluate with the real anomaly detector, not oracle failure times.
6. Build the benchmark by fault injection in demo pipelines so labels are known. Expect this to be a large share of the 50 to 70 hours. Single-fault cases first, then propagation cases, which are where LLM agents fail.
7. If an LLM is kept, give it the narrow job RCAgent and OpenRCA give it: choose queries over a read-only evidence store and write the explanation, with every cited fact required to match stored Evidence, and a fixed vocabulary of candidate assets and reasons. Rank deterministically and let the LLM only explain or re-rank; measure it against the no-LLM ranker.
8. Incident grouping in industry is a time window plus shared schema, run or lineage. A simple version (connected failed assets within a window) is enough; no research benchmark exists for it.
