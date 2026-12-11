# Threat model

DataFoundry runs on one machine for one user. It connects to databases the user registers as DataSources, keeps its own state in a local PostgreSQL (the app database), and writes log files and reports under `~/.datafoundry/`. This page lists what it protects, what it trusts, and the controls in place. Update it when a change adds a new input, output or stored value.

## What is worth protecting

- **Source credentials.** Passwords for the databases a user registers.
- **Source data.** Rows in those databases. DataFoundry reads structure and statistics, not whole rows.
- **Source structure.** Asset and column names can reveal a business on their own.
- **App state.** Snapshots, runs, claims and Verdicts are the record of what was observed and decided (rule 10).

## Trust boundaries

- **A DataSource is untrusted input.** Its asset names, column names, type names and values may contain anything, including markup or text crafted to mislead a reader.
- **The user and the local machine are trusted.** Anyone with the user's OS account can read `~/.datafoundry/` and the environment variables that hold passwords. DataFoundry does not defend against them.
- **The app database is trusted** but is not allowed to forget: see Immutability below.
- **Web pages in the user's browser are untrusted.** While `datafoundry serve` runs, any page the user opens can send requests to `127.0.0.1`. See The HTTP API below.

## Controls

### Credentials

- `source add` rejects a URL with an embedded password, including an empty one and a `password=` query parameter. Its error message does not echo the URL.
- A DataSource stores its URL without a password, plus the *name* of the environment variable that holds it (`--password-env`). `snapshot take` reads that variable at run time. No password is stored in app state, written to a log, or put in a report.
- `source list` prints each URL without its query string, which could hold another secret such as `sslpassword`, and never reads the password variable.
- The app database URL comes from `DATAFOUNDRY_DATABASE_URL` and is never logged.

### Read-only access to sources (rule 9)

- Every connection to a DataSource is read-only, whatever the role allows:
  - PostgreSQL connections set `default_transaction_read_only=on` at connect time.
  - SQLite files are opened with `mode=ro`.
  - MySQL and MariaDB, DuckDB files and Parquet or CSV folders are only ever reached through DuckDB (below); no other driver connects to them.
- Profiling runs in DuckDB, which attaches the source with `READ_ONLY`. A PostgreSQL, MySQL or MariaDB password reaches DuckDB through a temporary in-memory secret, not the `ATTACH` string.
- Use a role that can only read as well. `compose.yaml` creates `datafoundry_reader` for this. On MySQL or MariaDB, use a user with `SELECT` only.
- Reflection reads catalog metadata only. Later commands that profile data will read values through the same read-only connections.
- `datafoundry export --validate` writes only to the shadow database the user names. It refuses a database that holds any table or view, so neither a source nor the app database qualifies, and it rolls back everything it created. No source data is copied there, only the snapshot's table definitions. The shadow URL must not contain a password: PostgreSQL reads it from `PGPASSWORD`.

### MySQL and MariaDB sources

- `mysql://` and `mariadb://` URLs follow the same password rules as PostgreSQL: no password in the URL, `--password-env` names the variable.
- DuckDB's `mysql` extension attaches the server `READ_ONLY`. The structure is read from `information_schema` with `mysql_query`, limited to `DATABASE()`, the URL's database: no other database's names are read, and nothing from the URL is put into the query text.
- `READ_ONLY` is enforced by DuckDB, not by the server: the session is not set read-only on the server side, so a `SELECT`-only user is the server's own guard.
- The connection uses the extension's default `ssl_mode`, `preferred`: if the server offers no TLS, the password and values cross the network unencrypted, and the certificate is not verified. Use a local server or a trusted network.

### DuckDB files

- A `duckdb://` file is attached with `TYPE duckdb, READ_ONLY`, so DuckDB never picks a different reader from the file's header, and a missing file is refused, not created.
- A DuckDB file can hold views and macros written by whoever made it. Reading a view runs its SQL inside DuckDB, against the attached file only.

### Parquet and CSV folders

- A `files://` URL names a folder. Each `.parquet` or `.csv` file directly in it becomes a view in an in-memory database, read by `read_parquet` or `read_csv`; nothing writes to the folder. Other files and subfolders are ignored.
- File names are untrusted: they become quoted identifiers and literals only. Two files whose names differ only in suffix or case are refused.
- CSV column types are inferred by DuckDB's sniffer from a sample of rows, so a crafted file can make a column's type, and so its profile, misleading. The snapshot holds inferred types only; nothing is declared.
- Files are parsed by DuckDB's Parquet and CSV readers. As with SQLite, a file crafted to exploit a parser bug is not covered.

### Logs

- One JSONL file per invocation in `DATAFOUNDRY_LOG_DIR` (default `~/.datafoundry/logs`), plus human-readable lines on stderr.
- Never logged: raw argv, connection URLs, passwords, sample values, row data. SQLAlchemy's own logger, which would log statement parameters, is held at WARNING.
- Logged: IDs, counts, durations, error class and message, and the names of DataSources, assets and columns. Logs can therefore reveal source structure.
- A database driver's error message can echo a value or a host and user name. It is logged as the error message.
- Logs are kept forever, with no rotation. Delete the directory to remove them.

### Raw values

- Column profiles hold counts, lengths, and each column's minimum and maximum value. The minimum and maximum are real values from the source and are stored in app state.
- Findings will keep at most 10 sample values each, and never whole rows. There is no redaction option.
- When DuckDB cannot compare two columns, only the error class is kept: its message can quote a value.
- Role claims (ticket 016) hold structural features of their table (Key width, reference counts, row-count share, column counts by type) and its row count, never a source value. Their message names assets, never values.
- The four Finding kinds of issue #39 (suspicious declared links, duplicated attributes, history gaps and overlaps, denormalized columns) keep only counts and shares in Evidence, and only asset and column names and counts in their messages.

### Synthetic data (Data Mirage)

Data Mirage reads every row of a source's supported columns into memory, through the same read-only DuckDB attach (`packages/source_access`, ADR 0006). Nothing it logs holds a value: events carry IDs, counts and timings. The record (the JSON file beside the generated data, the `synthetic_dataset` row, `dataset.json` and `dataset.html`) holds structure, config, checks, scores, the report's aggregates, and the series and parent of a DatasetVersion, never a row ([ADR 0008](adr/0008-data-mirage-shows-aggregate-values.md)). The aggregates are:

- per numeric, date or time column, the source's and the copy's shares in bins whose edges are multiples of a rounded step around the 5th smallest and 5th largest source values, so no extreme value shows;
- per label column, the shares of at most 10 labels seen in at least 5 source rows, with every other label counted as other;
- per table, the Spearman correlations between its numeric and date columns;
- the names of the number, date, time and boolean columns whose fitted values all differ, which are generated as unique, and for each whether the copy kept it unique (issue 53): a name and a yes or no, never a value;
- the names of the pairs of date columns where the first is never after the second in any fitted source row, which tells that the source's dates are ordered, and per date column its weekday and month similarity (issue 62): names and scores, never a date or a share.

So the record holds common category labels and rounded ranges of the source: handle it like the source's own summary statistics. Fitted parameters are never stored.

A SyntheticDataset's data, in whichever format, is not anonymous, and nothing proves it is. It holds:

- category labels seen in at least 5 source rows (except with `dp`, below), with roughly their source frequencies;
- numbers, dates and times drawn between the source's own values, so the range and shape of each column carry over. A date moved after its start (issue 62, below) is that start plus a fitted gap, so it can pass the column's own source maximum;
- unique number, date, time and boolean columns kept unique (issue 53): a column whose fitted values all differ has its repeated draws drawn again. One that fills a dense range, such as consecutive integers, comes out as nearly the whole range in a new order, in effect a permutation of its values;
- dates kept in their source order within a table (issue 62): each date column is drawn from its own values. A date the source puts first in every fitted row sets a floor for the dates after it. In a row where a later date is drawn before that floor, it becomes the start plus a gap read among the fitted rows' own gaps. It reads among the gaps of starts on the same weekday when at least 5 fitted starts fall on that weekday, and among all fitted gaps otherwise. Where another generated row's own draw is that value, or null, and its start is not after the moved row's draw, the two rows swap their draws instead: a swap moves a value the copula drew to another row, never a new one. A pair is moved only when at least 5 fitted rows have a gap; with fewer, it is measured only. In moved rows, how long after one date another falls carries over. A gap fixed in the source stays fixed there, so a moved row takes a source row's later dates with its first. On AdventureWorks, the purchase orders' rare-copy rate rises from 0.2% to 2.1–2.3%, under its bound of 3.2–4.0%, and `production.workorder`'s from 1.3% to 4.2–4.3% (bound 23%);
- the source's row counts and children-per-parent counts; with `--scale` (issue #57) the row counts are multiplied, so dividing by the recorded scale gives approximately them back. The exceptions: counts are rounded, a non-integer scale resamples children-per-parent counts, and a junction table's groups are capped at the number of distinct parent combinations. Lookup tables and the tables `--keep` names come out as at scale 1, but with no role claims, or with a rejected role claim, a lookup table scales like any other. A larger copy draws more rows from the same fitted distributions; it does not dilute what each row reveals, and the privacy audit still compares the generated rows with the fitted and held-out source rows. Its rates are per generated row, so they stay about the same at any scale, while the absolute exposure, the number of copied rows and of distinct source records reproduced, grows with the scale (see the limits below);
- fresh key values (sequential integers, random UUIDs, random letters) and built-in text instead of high-cardinality text: fake emails and URLs on example.com, names from built-in lists, placeholder Latin, and phones and postal codes in a shape (digits and letters masked) that at least 5 source rows share, with fresh characters.

Share it only where you would share those summaries of the source.

Where `generate` writes (issue 58, rules 9 and 10):

- **SQLite file or Parquet folder:** an existing path is refused, and a source is an existing file, so it is refused too. Data is written to a `.partial` name first and renamed into place. A column's type name comes from the source and is untrusted: only its leading words, cut at the first constraint keyword, and a numeric size reach the SQLite DDL, and a binary column is declared `BLOB`.
- **PostgreSQL:** `--out` names a new database, which `generate` creates with `CREATE DATABASE`. An existing database is refused, both by a check before generating and by `CREATE DATABASE` itself, so no existing database is ever written to, the source and the app database included. A URL with the same host, port and database as the source's is refused before connecting. The role needs `CREATEDB`. If loading fails, the database it just created, left empty by the rollback, is dropped.
- **PostgreSQL credentials:** a URL with a password, or a `password=` query parameter, is refused; libpq takes the password from `PGPASSWORD` or `~/.pgpass`. `generate` prints the URL as given, so it never shows a password. An unparsable URL is reported without echoing it.
- **Output size:** the copy has about the source's row count times `--scale` rows. Generation holds them all in memory, about 1 KB a generated row, and writes them to the output: the local disk for a file or folder, and the PostgreSQL server's disk for a database. After reading the source and before generating, `generate` adds up the scaled row counts and refuses the run if they exceed `--max-rows` (default 10 million, about 10 GB of memory) or are not a finite number. The limit also applies to `dataset eval` and `scripts/mirage_latency.py`.

Every `generate` measures privacy risk ([ticket 104](../.wayfinder/104-dm-privacy-audit.md)) and records it: counts and shares, never values. Generators are fitted on a seeded 80% of each table's rows; the other 20% serve only this audit. Per table, over the modelled columns (keys, foreign keys and random text are fresh, so they are left out):

- **Exact-copy rate:** the share of generated rows equal to some source row. Reported only. Copies of common value combinations are unavoidable, so it does not warn.
- **Rare-copy rate:** the share of generated rows equal to a fitted row whose combination of values fewer than 5 source rows hold. The record also holds the natural rate, the same share for the held-out rows. That is what fresh rows from the source's own distribution score.
- **Distance to closest record:** the share of generated rows closer to a fitted row than to a held-out row. Both sets are sampled to the same size, at most 2,000 rows, so about 0.5 is good. The record gives the share's 95% Wilson interval over the compared rows, about ±0.02 at 2,000 rows. It leaves out the spread from sampling the reference rows, so it understates the sampling error.
- **Membership-inference AUC** ([issue #59](https://github.com/amarnath-parthiban/DataFoundry/issues/59)): a distance attack. It scores the same sampled fitted and held-out rows by their distance to the nearest generated row, and guesses that the nearer row of a pair was fitted. The AUC is the share of (fitted, held-out) pairs it orders right, ties counted half, with a 95% bootstrap interval. Reported only; it never warns.
- **Rare labels:** how many labels seen in fewer than 5 source rows appear in the generated rows.

A warning shows in three cases:
- The rare-copy rate is above the upper end of the 95% Wilson interval of the natural rate, on a table with at least 125 held-out rows and as many generated rows.
- The distance share is above 0.6 on a table with at least 100 held-out rows and as many generated rows.
- A rare label carries over.

On a smaller table the dataset page shows the rate or share, marked "too few held-out rows" or, at a scale well below 1, "too few generated rows" ([issue #146](https://github.com/amarnath-parthiban/DataFoundry/issues/146)), and `generate` names the tables whose copying it did not judge. Warnings never block the run; `generate` prints them. Ticket 104's amendments of 2026-12-01 and 2026-12-05 have the evidence for these rules. Every rate is per generated row, and the membership-inference AUC counts an exact copy anywhere among the generated rows, so a copy with more rows finds more copies: these figures compare only between copies at the same scale. At scale S the same rate means about S times as many copied rows.

These are risk measurements, not a privacy guarantee or proof of anonymity. Their limits:

- The fitted rows are sampled down to the holdout's size, so with the default 20% holdout a generator that copied every fitted row would score a share of only about 0.625. The rare-copy rate is the sharper test for copying.
- Small tables are not judged: the rare-copy rate does not warn under 125 held-out rows, nor the distance share under 100. Copying in a table with fewer than 125 held-out rows, about 625 rows at the default 20% holdout, can go unflagged.
- The exact-copy and rare-copy rates are shares of the generated rows, and the thresholds and ticket 106's pass bars were set on copies at scale 1. At `--scale` 10 the same rates mean about ten times as many copied rows, which can reproduce more distinct source records, so a copy that passes at scale 1 exposes more records at a larger scale. Only the rates are judged, never the absolute counts.
- A table whose rows are cells of a grid, such as one row per currency and day, has a natural rare-copy rate of 0 by construction, because no held-out cell can equal a fitted one. A generator that learns a pattern a whole group of rows shares then re-makes fitted cells and warns, even though it re-makes held-out cells as often. AdventureWorks' `sales.currencyrate` does this ([EVALUATION_STRATEGY.md](EVALUATION_STRATEGY.md#rare-copies-in-salescurrencyrate)).
- A copy of a combination that 5 or more source rows share is not counted. A combination that common does not single out one record, but it can still reveal a combination of attributes.
- Numbers are drawn between the source's own values, so a column's extremes carry over, and so do the extremes of the gap between two ordered dates; no rare-value test covers numbers or gaps.
- How much of a column's set of source values the copy covers is not measured. Every measure above compares rows, so a unique column over a dense range, which the copy reproduces almost in full, goes unseen.
- The membership-inference AUC is one simple attack, not the strongest one. An AUC near 0.5 means this attack finds no signal: a stronger attack, such as a shadow model, or an attacker with other data about a person might still find one. An AUC above 0.5 means fitted rows sit measurably nearer the generated rows, so the copy reveals something about which records were in the source. It does not say which rows, how many people are exposed, or what an attacker learns about them. For example, if one fitted row in eight has an exact copy, the AUC is about 0.56. The interval covers the sampling of the compared rows, not the choice of holdout. With few held-out rows a bootstrap interval is too narrow, and with one it is a single point, so the page marks the AUC "too few held-out rows" below 100, as it does the distance share. Exact copies count against every generated row, but other distances use only the same 2,000 sampled generated rows as the distance share, so near-copies in a larger table are partly missed.
- No linkage test is run.

The default generators give no differential privacy. An experimental `dp` generator (`--generator dp --epsilon <e>`, [ticket 109](../.wayfinder/109-dm-differential-privacy.md), [ADR 0013](adr/0013-dp-generator-stays-an-experiment.md)) adds noise to each modelled column's histogram and to each pair's rank correlation. Per table, those noisy value shares and rank correlations are epsilon-differentially private for neighbouring sources (one row's values of that table differ) that agree on everything below; it gives no protection to a row that alone sets a column's range or holds a value no other row holds. None of the following is private, and the guarantee does not cover it:

- row counts, keys, links and children-per-parent counts, made as the default generator makes them;
- the columns made at random (text shapes, byte lengths), and which columns are modelled and how;
- each number, date or time column's minimum, maximum and decimal places, which set its bins, so a column's extremes still carry over;
- the set of values of each label column, and of each other column with at most 50 distinct values. A value whose noisy count is under 5 is dropped, but one that survives the noise is generated even if a single source row holds it: on Chinook at small epsilons, the rare-copy rate of small tables rises above the default generator's ([ticket 109](../.wayfinder/109-dm-differential-privacy.md)). The audit's rare-label check covers non-number columns only, so a rare value of a few-valued number or date column that `dp` copies raises no warning;
- the record: it stores `config.epsilon` with the seed and the generator, and fidelity, the privacy audit and the charts are computed from the source without noise, so `dataset.json`, `dataset.html` and the `synthetic_dataset` row reveal as much as for any other generator.

A person with several rows, in one table or across tables, spends epsilon once per row. Each `dp` generation from the same source spends epsilon again: k datasets cost k times epsilon, `dataset eval`'s three seeds included, and nothing tracks the total. The noise comes from the operating system's random source, not from the recorded seed, so the data cannot be made again from the record. It is drawn in floating point, which in theory leaks through its low bits (Mironov, 2012), and each draw starts from a 53-bit uniform, which caps how far the noise reaches: the guarantee is (epsilon, delta of about 2^-53) at best until an exact discrete sampler replaces it. This is a prototype, not an audited DP library: treat its output like the default generator's, with less detail in the modelled columns.

Dataset versions ([ticket 110](../.wayfinder/110-dm-dataset-versions.md)):

- The series name given to `generate --series` is checked against the source-name rule before anything is read, and it is never logged.
- `dataset diff` prints only what the two records already hold: their IDs, series and parents, the source name, run, snapshot, Data Mirage version and SHA-256; the config fields that differ, which can include table names in `table_rules`; row counts per table; the median of each Fidelity metric family; the worst judged table's privacy rates; and the warning count. It prints no value, label, bin or chart. Control characters are stripped from the table names it prints. It stores nothing.

The optional SDV generator (`--generator sdv`, [ADR 0011](adr/0011-sdv-as-an-optional-generator.md)) goes through the same audit, but it keeps labels seen in fewer than 5 rows, which the built-in generator drops. Expect rare-label warnings from it. Installing its extra adds SDV (Business Source License 1.1), torch, pandas and about 40 other packages from PyPI, unpinned beyond `uv.lock`. The adapter turns SDV's own INFO logging off; those events carry counts and IDs, not values.

### Reports

- `datafoundry report` writes `~/.datafoundry/reports/<run-id>/run.json` and `run.html` (or `--out`). They hold asset and column names, each column's minimum and maximum value, and the counts behind each claim. A role claim adds its table's structural features and a message naming assets, never a value. A run analyzed with `--narrate` adds each Narration that passed with its text, the model's name and digest, and, for each rejected answer, its failure class and detail (see Narration below). They hold no password and no URL. `run.html` embeds the whole of `run.json`, so share it only where you would share the JSON.
- `datafoundry run diff` writes `diff.json` and `diff.html` to `~/.datafoundry/reports/<old-run-id>-<new-run-id>/` (or `--out`). They hold the two runs' changed claims with their Evidence and Verdicts, including Verdict notes, and the same kind of names and counts as `run.json`. `diff.html` runs no script and its Content-Security-Policy (`default-src 'none'`) allows none; every value is HTML-escaped.
- `datafoundry autopsy report` writes `investigation.json` and `investigation.html` to `~/.datafoundry/reports/<investigation-id>/` (or `--out`); `autopsy eval` writes `autopsy_evaluation.json` and `autopsy_evaluation.html` to a new directory. They hold node ids (Workflow namespaces, Job and dataset names), job states, ExecutionEvent ids, column names from schema diffs, and statistics from the events: row and file counts, null and distinct shares, orphan counts and numeric columns' maxima. They never hold a row value or an OpenLineage `errorMessage`: that is stored as received in `execution_event` and never logged or shown. Both pages run no script, their Content-Security-Policy (`default-src 'none'`) allows none, and every value is HTML-escaped; a test puts `<script>` into an Evidence detail.
- `scripts/evaluate_holdout.py` writes a holdout's report, `reports/v<version>/holdout.json` for the sealed holdout and `reports/v<version>/ctu_financial.json` for the retired one, which a release commits and publishes. They hold metrics and every missed Key and Relationship by name: the asset and column names of each miss. Publishing them is part of scoring a holdout once; they hold no row value.
- `datafoundry autopsy split` copies the lines of an OpenLineage file, as received, into one file per WorkflowRun in `--out`. A copied line may hold an `errorMessage`, so the split files need the same care as the file they came from. Each file is named by a runId that has already been parsed as a UUID, so an event cannot choose a path. Every line is validated before any file is written, and an existing file is never overwritten.
- Every report page shares the chrome from `packages/report_kit` (ADR 0012): a top bar, a skip link and a footer, with no script. Its links go only to anchors on the page and to the JSON file written beside it, so it adds no fetch and no way out of the page's folder. Tests hold the run and dataset pages to that.
- `run.html` fetches nothing: Cytoscape.js 3.35.0 is vendored in the package and inlined, pinned by a test to the sha256 of the file in its npm tarball. A Content-Security-Policy (`default-src 'none'`, scripts only with the page's random nonce) stops a browser loading anything else.

### Narration (the local LLM)

- `datafoundry autopsy narrate` sends one prompt to Ollama at `127.0.0.1:11434`, or at `OLLAMA_HOST` when it is set; nothing leaves the machine unless `OLLAMA_HOST` points elsewhere. The adapter in `packages/ai` ignores `HTTP_PROXY` and the system proxy settings, so no proxy sees a prompt, and its error messages print the URL without any `user:password@`. The prompt holds the top 3 Suspects' Evidence: node ids, job states, metric names, Evidence details (column names from schema diffs, "FAIL event with errorMessage") and the statistics. It never holds a row value, an `errorMessage`, an ExecutionEvent id or a time.
- Node ids and column names come from the ingested events, so whoever writes those events can put text into the prompt. The answer cannot act on it: the model has no tools, its answer is parsed against a schema, and `check` keeps only statements about the top Suspects that cite their own events and quote their own numbers. A statement's free text is still the model's, so a valid Narration can say something untrue in words; the ranking, never the Narration, is the result.
- Statement text may not contain control characters, so printing it cannot move the cursor or change a terminal's state, nor zero-width or bidirectional marks (U+200B-U+200F, U+202A-U+202E, U+2066-U+2069), so it cannot hide or reorder what a reader sees. Both modules' Narrations share this rule (`ai.SENTENCE`).
- The model's raw answer is stored in `model_invocation` and never logged. The model is pinned by digest: a changed model under the same name is refused.
- `datafoundry analyze --narrate` ([ticket 018](../.wayfinder/018-sa-narration.md)) sends one prompt per selected Relationship to the same local Ollama. The prompt holds that claim's Evidence: table and column names, feature names, confidences, feature values and pushes, rival subjects and counts. Evidence holds statistics only, so no row value is sent. Table and column names come from the analyzed database, so whoever named them can put text into the prompt. The answer is parsed against a schema of two sentences with no control characters, and every number and every name-like word (an underscore or an inner capital) must be in the claim's Evidence. Plain words are not checked, so a valid Narration can still say something untrue; the claim and its score, never the Narration, are the result.
- Hostile names can steer those unchecked words. A table named like an instruction can lead the model to write a URL or a command in plain words, and if the numbers and name-like words still check out, `run.html` shows that sentence. Its caption says only the numbers and identifier-like names were checked. Treat a Narration as text from the database's author, not from DataFoundry.
- Only a Narration that passed is kept with its text, in the run's `run_metadata`. A rejected answer keeps its failure class and a detail, never its text. The detail names a field of the schema (never a key the model wrote: an unknown key shows as `answer`), or the number or the name-like word at fault, which holds only ASCII letters, digits and underscores. `run.html` inserts the text with `textContent`. Without `--narrate`, and with Ollama down, nothing is sent and the run is unchanged.
- `datafoundry narrate-eval` writes `narration_evaluation.json` to a new directory. It holds the benchmarks' Relationship subjects (public table and column names), each answer's failure class and detail, the text of each Narration that passed, its latency and token counts, and the model's name and digest. It prints each case's subject and failure detail to stderr, never a rejected answer's text.

### Verdicts

- A Verdict stores who decided (the OS username, or `--by`) and an optional note of up to 2,000 characters. Both appear in later `run.json` and `run.html` files of the same source.
- The note is free text, so it is never logged: the `verdict.recorded` and `contract_verdict.recorded` events carry only IDs and the decision.
- A Verdict posted through the HTTP API is recorded by the same use case, so the same holds. Its `decided_by` defaults to the OS user running `datafoundry serve`.
- A reject changes later runs of its source: the claim is not selected again, and a rejected Key takes its Relationships with it (ticket 017). Each run's config lists the IDs of the Verdicts that did so, and the report shows each with who decided it and when (not its note), so a suppression is always traceable to who decided it. A Verdict counts only for a candidate, and shows only on a later claim, with exactly the names of the claim it was made on: a `subject_key` joins names unescaped, so a column named `a, b` would otherwise share one with the Key `(a, b)`. Verdicts never reach the scoring model or `eval`, so a bad reject cannot skew the evaluation or another source.

### The HTTP API

`datafoundry serve` ([ticket 019](../.wayfinder/019-local-http-api.md), [ADR 0015](adr/0015-local-http-api-without-authentication.md)) is the one thing that listens on a port. It serves the same sources, snapshots, runs (with the run's report), SyntheticDatasets and Investigations the CLI shows, and records Verdicts. It has no authentication, so it relies on these controls instead:

- **Localhost only.** It listens on `127.0.0.1` only; there is no option to choose another address. The app also answers only requests whose TCP peer is a loopback address, so serving it another way on another address still answers no other machine. Proxy headers are ignored.
- **Every local process is trusted with it.** Loopback is not the user: any process on the machine, under any OS account, and possibly a container reaching the host through `host.docker.internal` (which can send any `Host` it likes), can call the API. It can read every report the CLI can, fetch the CSRF token from `GET /api/csrf`, and post Verdicts, which are recorded under the name of the user running `serve`. Do not run `serve` on a machine you share.
- **DNS rebinding.** A page on a name the attacker controls can point that name at `127.0.0.1` and become same-origin with the API. Every request must carry a `Host` of `127.0.0.1` or `localhost` (any port), or it gets a 403, so such a page can neither read nor post.
- **No CORS.** No response carries an `Access-Control-Allow-Origin` header, so a page from another origin, another local port included, cannot read any response. The web page in `apps/web` reaches the API through its own dev server's proxy, so it is same-origin. That dev server listens on 127.0.0.1, turns its CORS off, checks its own `Host` header and passes the browser's `Host` on to the API, so the API's rebinding check still sees it.
- **Framing.** Every API response and the web page carry `X-Frame-Options: DENY` (the page also sends `Content-Security-Policy: frame-ancestors 'none'`), so no other page can frame them and trick a click into a Verdict, which cannot be undone. API responses also carry `X-Content-Type-Options: nosniff` and `Cache-Control: no-store`.
- **CSRF.** The only write is `POST /api/verdicts`. Before any body is read, every request other than a GET or HEAD must carry an `X-CSRF-Token` header equal to a secret made at startup (32 random bytes), which only `GET /api/csrf` returns, compared in constant time; an `Origin`, when present, must be `http://127.0.0.1` or `http://localhost` on any port (`null` is refused); and a `Content-Length` of at most 32 KiB is required. Without CORS no other origin can read the secret, and a custom header cannot be sent cross-origin without a preflight, which fails. A double-submit cookie was not used: cookies are not isolated by port, so any other site on `127.0.0.1` could read or set it.
- **Input.** Every record ID in a path or query is parsed as a UUID. `?source=` takes a source name, and a 404 echoes it back in its JSON `detail`. A Verdict body is validated (decision `accept` or `reject`, a note of at most 2,000 characters, no other fields) before the use case runs. An unexpected `KeyError` or `IndexError` gives a plain 500 that shows no key. No endpoint takes a URL, a path or a password, and none analyzes, generates or reads a source.
- **Output.** Responses are JSON. Lists show a source's URL without its query string, as the CLI does. Run, dataset and investigation responses are the same documents as `run.json`, `dataset.json` and `investigation.json`, so they hold the same names and statistics as those files. The web page inserts every name as text, never as HTML.
- **Logs.** `serve` is one invocation with one trace ID; a Verdict posted through it logs `verdict.recorded` under that ID. Reads log nothing. Uvicorn's access lines, which name the path, go to stderr only.
- **No third-party scripts.** FastAPI's `/docs` and `/redoc` pages, which load scripts from a CDN, are turned off.

### Testing a live target (ContractBreaker)

[Ticket 310](../.wayfinder/310-cb-target-safety.md) decides these controls, and `datafoundry contract run` meets them. `datafoundry contract report` writes the run's page with no script and a Content-Security-Policy that forbids every fetch, and escapes every path, message, URL, header and body, since the service under test chose them; a test reports a run that holds `<script>` in them. It shows only what the run stored, and leaves out the replay file. The page does not show the kept pytest and JUnit reports: `contract report` writes them as files beside it, unescaped and with response bodies, so treat them as the storage paragraph below says.

- Targets: the sample service shipped with the module, and a service on localhost given by URL behind an explicit flag. Nothing else.
- ContractBreaker's own checks run inside Schemathesis and send their extra requests through it, so the rate limit and the filtered credential apply. Against a user's service only the GET check runs: it sends each GET that succeeded once more. The PUT and DELETE checks only repeat requests that go to the sample service alone (ADR 0017, own checks).
- The localhost check is made after name resolution: a name that resolves to an address that is not loopback is refused. Redirects are not followed. Neither DNS rebinding nor a redirect can reach another host.
- Only GET, HEAD and OPTIONS are sent to a user's service by default. POST, PUT, PATCH and DELETE go only to the sample service or to a disposable database (rule 9). Filtering operations by method is not enough: Schemathesis 4.35.0's coverage phase also sends undocumented methods, DELETE included, to every path to look for a 405. The adapter turns that off (`unexpected-methods = []`), and a test counts the methods the service itself receives.
- The adapter is handed the resolved address, not the name, so Schemathesis makes no second lookup. It runs with `--max-redirects 0`.
- Each run against a user's service stops at 1,000 requests or 5 minutes and sends at most 10 requests a second, unless the user raises these.
- Credentials for the target are read only from an environment variable the user names, never from a command-line value. The adapter writes only the variable's name into Schemathesis's config (`${NAME}`), so the value is on no command line, in no process list and in no file. `Authorization`, `Cookie`, `Set-Cookie` and any header the user lists are removed from stored reproductions, Schemathesis's pytest and JUnit reports, and logs, and the value itself is blanked wherever else it appears; a test puts a raw token back into a recorded report and checks none survives. Schemathesis's own sanitization is off, since it also masks generated fields such as `author_id`, which replay must send; the recordings hold the raw token, and the test checks the filter removes it from them. Schemathesis's cache, which holds its crash files with response bodies, and its working folder are in a temporary folder deleted after each run.
- The spec and every response are untrusted input: escaped in reports and capped at 1 MB per stored body.
- What is stored (migration `0007`, ticket 309): the spec's text (at most 10 MB, read once and handed to Schemathesis, so the stored Contract is the one tested), the run's settings, and per Violation the filtered reproduction, the check's first paragraph (at most 1 KB), the status code and the content type. Never a response body. Since migration `0008`, also Schemathesis's crash file for the Violation, scrubbed the same way and with every response body and header and its curl sample removed, so `contract replay` can send it again. Since migration `0009`, also Schemathesis's junit report and pytest file for the run (ticket 303's regression test and CI report): the credential blanked in every form it is written in, but response bodies kept, since the tests assert on them. Treat `contract_run_report` and the `junit.xml` and `test_contract_run.py` that `contract report` writes like the service's responses. A replay goes only to the run's target: a fresh sample service, or the run's own service, resolved and checked as loopback again, behind `--allow-local`, with GET, HEAD and OPTIONS only (a crash file holding any other method is refused) and the run's redirect and rate limits in Schemathesis's config file. A spec given by URL is fetched with no proxy and no redirect, and Schemathesis runs with `NO_PROXY=*`, so a proxy set in the environment cannot carry requests or the credential off this machine.
- No LLM reads a spec or a response in the MVP (ticket 307), so neither can carry instructions to one. When an LLM comes in, this section is revisited.

### Running an Intent (Intent Compiler)

Tickets [406](../.wayfinder/406-ic-validation-permissions.md), [407](../.wayfinder/407-ic-execution-safety.md) and [410](../.wayfinder/410-ic-interface-persistence.md) decide these controls, and ADR 0018 records the shape: the only SQL that runs is what the compiler builds from a checked, typed IR.

- No SQL or code written by a person or a model runs. An Intent is 13 typed operations; an expression is parsed by sqlglot into a whitelisted tree (columns, literals, arithmetic, comparisons, `and`, `or`, `not`, `is null`, `days_between`), and anything else is refused by name. The compiler builds every statement from sqlglot objects, never by joining strings, and golden tests fix its output.
- The written form is YAML read with safe-load semantics and YAML 1.2's booleans; aliases, duplicate keys and files over 64 KB are refused.
- Only a DataSource registered with Schema Archaeologist, with a snapshot, can be read, and only its tables in that snapshot. A run fails with `source_changed` before reading when a read table's structure differs from the one the Plan was checked against.
- DuckDB runs in memory with one thread, no extension autoload or autoinstall, no spilling to disk (`temp_directory` empty), a memory limit, a timeout and a row limit. The source is attached read-only through `source_access`, and a PostgreSQL password travels as a parameter, never in a URL or a log.
- A Plan that exports, or that a model produced, runs only after a person's Approval, which holds the Plan's hash; an Approval of another hash does not count. An export goes to a new folder under the `--out` the user names, written as `.partial` and renamed only once every Step succeeded; an existing folder is refused.
- What is stored (migration `0010`, append-only): the Intent, each compile attempt with its validation result and Plan (the compiled SQL included), Approvals, model calls and PlanRuns with their events. Never a row read from a source, a credential or DuckDB's error message, which can quote a value. The result is `result.parquet` in the run folder (`~/.datafoundry/intent-runs/` by default): treat it like the source. A Request's text is stored with its Intent, since a person approves the Plan beside it, and never logged.
- The front end (`compile --request`, ticket 405) shows the local model table and column names, type families and Keys, never a row or a value, through `packages/ai`, which ignores proxies. Its answer is JSON held to a schema narrowed to the source, then the same parser and passes as a written Intent; a Request cannot mark a Plan approved, and every Plan from one needs an Approval. A Request is untrusted text: it can steer the model, but only towards an Intent that passes the checks and waits for a person. The evaluation's text-to-SQL baseline asks the same model for SQL; sqlglot parses it to score it, and nothing runs it.
- `plan.html`, `plan_run.html` and the page of a `report` Step have no script and a Content-Security-Policy that forbids every fetch. Every name, title, Request and value is escaped; a test reports a title, Request and approver holding `<script>`. `plan_run.html` holds no rows; a `report` Step's page holds up to 1,000 rows of the source by design.

### Untrusted names in output

- Names from a DataSource are printed to the terminal as plain text.
- `run.html` treats them as hostile. The run's JSON is embedded in a `<script type="application/json">` element with `<`, `>` and `&` escaped, so a name cannot close the element. The page script inserts every name with `textContent`, never as HTML, and the CSP nonce blocks any injected script or inline handler. A test analyzes a table named `</script><img src=x onerror=alert(1)>`.

### Immutability (rule 10)

- Repositories offer no update or delete.
- PostgreSQL triggers raise on UPDATE, DELETE and TRUNCATE of `schema_snapshot`, `analysis_run`, `column_profile`, `claim` and `verdict` (the last from migration `0002`), `synthetic_dataset` (migration `0003`), and Pipeline Autopsy's `workflow_run`, `execution_event`, `investigation`, `model_invocation` and `narration` (migration `0004`), and ContractBreaker's `contract`, `contract_run`, `contract_violation` and `contract_verdict` (migration `0007`), and Intent Compiler's `intent`, `intent_plan`, `intent_approval`, `intent_model_invocation`, `plan_run` and `plan_run_event` (migration `0010`). Since migration `0005`, the check `ck_claim_kind` also refuses a claim whose kind is not key, relationship, finding or role. Since migration `0006`, a SyntheticDataset's series and parent are columns of its own immutable row, set when it is stored: a new DatasetVersion points at its parent and never changes it. Since migration `0008`, a Violation's replay file is a column of its own immutable row, set when it is stored.
- There is no delete command. To reset, drop the app database.

### Downloaded code

- On first use DuckDB downloads its `sqlite`, `postgres`, `mysql` and `tpch` extensions (`mysql` only when a MySQL or MariaDB source is used) from its signed extension repository and caches them under `~/.duckdb`. Later runs work offline.

### Benchmark downloads

`eval` downloads benchmark files the first time it needs them. They are data, not trusted code. A benchmark's `ground_truth.json`, `undeclared_but_valid.json` and `roles.json` are different: they ship in the package and are trusted like its code, so a change to them is reviewed like a code change.

- Each file is fetched over https only, from the URL in its benchmark's `source.json`, and must match the sha256 pinned there. A redirect to anything but https is refused. A file with no pin, or a different hash, is refused. Each file is cached in its own directory under `~/.datafoundry/benchmarks/downloads/` and is never executed.
- The real control is the pin: it names a file someone read before pinning it. On top of that, PostgreSQL dumps go through a tripwire, not a parser or a sandbox. It refuses SQL that reaches outside the benchmark's own database: `COPY` to or from a program, a server file or `STDOUT`; file and large-object functions; roles, databases and tablespaces; `ALTER SYSTEM`; foreign servers and languages; and extensions other than `uuid-ossp` and `tablefunc`.
- Ownership and privilege statements and psql meta-commands are dropped. The one exception is `\copy`, which may read only a file unpacked from the benchmark's own pinned archive. Archives unpack only plain files, by base name, into a work directory.
- Each PostgreSQL benchmark gets its own database, `datafoundry_bench_<name>_<hash>`, on the server in `DATAFOUNDRY_BENCHMARK_DATABASE_URL`. Use a disposable server or the test server, not one that holds data you care about: the role needs `CREATEDB`, and an incomplete benchmark database is dropped and rebuilt. Each also gets a dirty variant, `datafoundry_bench_<name>_dirty_<hash>`, copied from it with `CREATE DATABASE ... TEMPLATE` and then changed. No other database is touched.
- The benchmark password reaches DuckDB through a temporary in-memory secret, and the DataSource URL of a benchmark database carries no password.
- The sealed holdout, MusicBrainz (ticket 015), is downloaded once by `scripts/dump_holdout.py musicbrainz` over https: MetaBrainz's sample dump from `data.metabrainz.org`, and five schema scripts of musicbrainz-server from `raw.githubusercontent.com` at a pinned commit. A redirect to anything but https is refused. The files go into their own directory, `holdout/musicbrainz-downloads/`, and each file's sha256 is recorded in the holdout's `source.json` on that run, so the pin vouches for what was downloaded then, not that anyone read it. The pins are enforced from then on: a rerun rebuilds the file from the pinned downloads, and deletes and refuses any download, new or reused, that does not match its pin, and refuses a rebuilt file that does not match the file's pin. The schema scripts are parsed, never run. A script is refused if it holds anything but schema declarations (tables, indexes, constraints, sequences, types and comments); any line starting with a psql meta-command other than `\set ON_ERROR_STOP`; SQL the splitter does not read (`$$`, `/*`, a backslash outside quotes, or an escaped quote in an `E'...'` string); or anything the tripwire above refuses. The archive is read as a stream and never unpacked to disk, so its member names cannot write outside the cache. Only regular files are read, a row may be at most 64 MiB, and the archive may unpack to at most 20 GB. Its rows reach SQLite only as bound parameters, every identifier is quoted, and only a numeric size from a column's type reaches the SQLite DDL. Errors name no table or column, so a failed build does not show the holdout's structure.
- The retired holdout, CTU Financial, was read once from CTU's public MariaDB server by `scripts/dump_holdout.py`, through DuckDB's `mysql` extension (downloaded on first use like the others), read-only. The published guest password comes from `CTU_RELATIONAL_PASSWORD` and reaches DuckDB in a temporary secret; it is never printed or stored. The connection may be unencrypted, so the dump is trusted only through the pin taken on that one run, and the file is treated like any other benchmark download.

## Not covered

- Encryption at rest of the app database, logs or reports. Use full-disk encryption.
- Several users or a network-exposed service. The HTTP API has no authentication and no TLS because it answers this machine only; exposing it through a tunnel or a reverse proxy is not supported.
- Other local processes and accounts calling the API. Any of them can read through it and post Verdicts under the serving user's name, and a posted reject keeps its claim from being selected in later runs of that source, so do not run `datafoundry serve` on a shared machine. Handing the CSRF token only to the user (printed at startup, or in a file only they can read) instead of from `GET /api/csrf` would stop other accounts posting Verdicts; it is a follow-up.
- Differential privacy for a whole SyntheticDataset. The experimental `dp` generator covers part of each table only (above).
- A malicious SQLite, DuckDB, Parquet or CSV file that targets a parser bug. DataFoundry relies on the SQLite library bundled with Python and on DuckDB's own readers.
- A malicious `.tar.xz` archive that targets a bug in Python's `tarfile` or `lzma` modules, which read the MusicBrainz holdout's archive. The caps above bound what it unpacks to, not the parsers themselves.
