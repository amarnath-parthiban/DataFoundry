# Releasing

A release is a tag on `main` plus the artifacts that let anyone check its numbers without retraining (tickets 008 and 011). Only the maintainer tags and publishes.

## What a release commits

Under `reports/v<version>/`, which GitHub Pages serves (ticket 014):

- `evaluation.json` and `evaluation.html`: the leave-one-database-out evaluation of all six benchmarks on PostgreSQL, with dirty variants and the ablation.
- `holdout.json`: the one evaluation of the sealed holdout, with the shipped model. Up to 0.2.0 that was CTU Financial; from the next release that changes the model it is MusicBrainz ([ticket 015](../.wayfinder/015-holdout-rotation.md)).
- `ctu_financial.json`: CTU Financial, retired, scored the same way as an unsealed reference.
- `latency.json`: TPC-H SF1 analyzed on SQLite and on PostgreSQL, with each phase's time and the row counts. The TPC-H fold model scores it.
- `pagila-clean/` and `pagila-dirty/`: `run.json` and `run.html` for stripped Pagila and its dirty variant. Both are scored by the Pagila fold model, so their confidences match the held-out Pagila numbers.
- `demo.gif`: the README's demo (ticket 009, steps 3 and 6), recorded from the clean Pagila report and the evaluation page.

Under `modules/schema_archaeologist/src/schema_archaeologist/scoring_models/`:

- `sa-model-<version>.json`, trained on all six benchmarks.
- `sa-model-<version>-without-<database>.json`: the six fold models, from the same `eval` run.

## Steps

1. Branch from `main`.
2. Set the version in the three `pyproject.toml` files (root, `apps/cli`, `modules/schema_archaeologist`), then run `uv lock`. The algorithm version, and so every model's version, comes from it. Leave `DEFAULT_MODEL` pointing at the previous model for now: `eval` loads it.
3. Start PostgreSQL (`docker compose up -d`) and set `DATAFOUNDRY_BENCHMARK_DATABASE_URL` and `DATAFOUNDRY_TEST_DATABASE_URL` to its maintenance database.
4. Run the evaluation, into a new directory:

   ```sh
   uv run datafoundry eval --engine postgresql --out reports/v<version>
   ```

5. Move `sa-model-<version>.json` and the six `-without-` files from that directory into `scoring_models/`, `git rm` the previous release's model files (the prior stays), and point `DEFAULT_MODEL` in `infrastructure/models.py` at the new file.
6. Write the sample reports with the Pagila fold model:

   ```sh
   uv run python scripts/sample_reports.py reports/v<version>
   ```

   Then record the demo GIF from them. The script drives the installed Microsoft Edge through Playwright and encodes with [gifski](https://github.com/ImageOptim/gifski); gifski is not a project dependency, so get its binary from its GitHub release and check its sha256 against the release's.

   ```sh
   uv run python scripts/demo_gif.py reports/v<version> <path to gifski>
   ```

7. Time TPC-H SF1 on both engines with the TPC-H fold model. The first run generates SF1, which is never committed: about 1 GB in the benchmark cache, and a database on the server.

   ```sh
   uv run python scripts/latency.py reports/v<version>/latency.json
   ```

8. Evaluate the sealed holdout, once, with the shipped model. The sealed holdout is the one `SEALED_HOLDOUT` in `evaluation/benchmarks.py` names: MusicBrainz, sealed on 2026-12-05 ([ticket 015](../.wayfinder/015-holdout-rotation.md)). Do this only at a release, and never look at the holdout before it. If its number disappoints, it is still the number: publish it, and do not change the model for this release because of it. Then score CTU Financial, retired, as a reference.

   ```sh
   uv run python scripts/evaluate_holdout.py musicbrainz reports/v<version>/holdout.json
   uv run python scripts/evaluate_holdout.py ctu_financial reports/v<version>/ctu_financial.json
   ```

   **When a holdout retires:** after the first scored evaluation that materially influences model or system changes. If this release's holdout score leads to a change, move the holdout from `SEALED_HOLDOUT` to `RETIRED_HOLDOUTS`, record why in a wayfinder ticket, and seal a new holdout before the next release that changes the model. A retired holdout stays an unsealed reference: it is scored the same way, but never reported as a holdout result.

   A holdout is dumped once, before the first release that evaluates it, with `scripts/dump_holdout.py <name>`. The script writes a SQLite file with the source's declarations to `<DATAFOUNDRY_BENCHMARK_DIR>/holdout/`, and the holdout's pin to `evaluation/holdout/<name>/source.json`. It prints no table or column name. It never writes a holdout's package data twice. The file is never committed: a later release needs the same file, matched by its sha256. For MusicBrainz it downloads MetaBrainz's sample dump and the musicbrainz-server schema scripts, pinned in `source.json`, into `holdout/musicbrainz-downloads/`, and writes no ground truth: that is derived from the file's declarations when the holdout is scored. Once pinned, running it again rebuilds the file from the pinned downloads, fetching any that are missing, and refuses any download or result that does not match its pin: that is how another machine gets the same file (on 2026-12-05 a rebuild gave the pinned sha256). Copying the file works too. For CTU Financial, a second run is refused. CTU Financial was dumped on 2026-11-30 from CTU's public MariaDB server, with the published guest password in `CTU_RELATIONAL_PASSWORD`, and its ground truth is committed in `evaluation/holdout/ctu_financial/`.
9. Update the "Current numbers" in `docs/EVALUATION_STRATEGY.md`, the `EXPECTED` guards in `scripts/verify.py` that moved. Publish the results on the website and in the README ([how](#publish-the-results)).
10. Run `uv run python scripts/verify.py` against PostgreSQL. Every check must pass.
11. Open a pull request, let CI pass, and squash-merge it.
12. **With the maintainer's OK only:** tag the merge commit and push the tag:

    ```sh
    git tag -a sa-v<version> -m "Schema Archaeologist <version>"
    git push origin sa-v<version>
    ```

    Pushing the tag runs `.github/workflows/pages.yml`, which publishes `reports/` to GitHub Pages. The `github-pages` environment only deploys from branch `main` and tags matching `sa-v*` (a repository setting, added 2026-11-30 after the `sa-v0.2.0` run was rejected). A tag outside that pattern fails at the deploy step.

13. **With the maintainer's OK only:** publish a GitHub release from the tag. Attach the evaluation page and the sample reports, and say whether the pass bar was met.

## Data Mirage

Data Mirage releases on its own version and tags, `dm-v<version>`. It fits nothing that ships, so there is no model to move and no holdout to open: a release is its evaluation and one round trip, on the Schema Archaeologist model already in `scoring_models/`.

### What a release commits

Under `reports/mirage/v<version>/`:

- `mirage_evaluation.json`: all six benchmarks through generation on PostgreSQL, seeds 0, 1 and 2, against the ticket 106 pass bar, with each run's time. The first release under pass bar version "3" also records version "2"'s verdict on the same runs (`compared_bar`, issue #51); after that release, `scripts/mirage_reports.py` drops it.
- `pagila/round_trip.txt`: ticket 107's comparison of the Relationships inferred from stripped Pagila and from its stripped synthetic copy.
- `pagila/dataset/`, `pagila/source/` and `pagila/synthetic/`: the synthetic copy's `dataset.json` and `dataset.html`, and `run.json` and `run.html` for both analyses, scored by the Pagila fold model.

The synthetic SQLite files are never committed.

### Steps

1. Branch from `main`.
2. Set the version in `modules/data_mirage/pyproject.toml`, then run `uv lock`.
3. Start PostgreSQL (`docker compose up -d`) and set `DATAFOUNDRY_BENCHMARK_DATABASE_URL` and `DATAFOUNDRY_TEST_DATABASE_URL` to its maintenance database.
4. Write the reports, into a new directory:

   ```sh
   uv run python scripts/mirage_reports.py reports/mirage/v<version>
   ```

5. Update the Data Mirage numbers in `docs/EVALUATION_STRATEGY.md`. Publish the results on the website and in the README ([how](#publish-the-results)).
6. Run `uv run python scripts/verify.py` against PostgreSQL. Every check must pass.
7. Open a pull request, let CI pass, and squash-merge it.
8. **With the maintainer's OK only:** tag the merge commit and push the tag:

   ```sh
   git tag -a dm-v<version> -m "Data Mirage <version>"
   git push origin dm-v<version>
   ```

   Pushing the tag runs `pages.yml`. Before the first `dm-v*` tag, the maintainer adds `dm-v*` to the `github-pages` environment's deployment tags, or the deploy step fails as `sa-v0.2.0`'s first run did.

9. **With the maintainer's OK only:** publish a GitHub release from the tag. Attach the dataset page and the round trip, and say whether the pass bar was met.

## ContractBreaker

ContractBreaker releases on its own version and tags, `cb-v<version>`. It fits nothing and needs no database or LLM: a release is [ticket 308](../.wayfinder/308-cb-evaluation.md)'s benchmark on the sample service, its sealed holdout run once, and ticket 309's worked example.

### What a release commits

Under `reports/contract/v<version>/`:

- `development/`: `contract_evaluation.json` and `.html`, the 18 development defects and the clean control, seeds 0, 1 and 2, against pass bar version 1, with plain Schemathesis as the baseline.
- `holdout/`: the same for the 6 holdout defects. Run them only at a release, and never before it. If the number disappoints, it is still the number: publish it, and change no check for this release because of it.
- `demo/`: the worked example's `contract_run.json`, `contract_run.html`, `junit.xml` and `test_contract_run.py`.

### Steps

1. Branch from `main`.
2. Set the version in `modules/contract_breaker/pyproject.toml`, then run `uv lock`.
3. Write the reports, into a new directory:

   ```sh
   uv run python scripts/contract_reports.py reports/contract/v<version>
   ```

4. Update ContractBreaker's numbers in `docs/USAGE.md`. Publish the results on the website and in the README ([how](#publish-the-results)).
5. Run `uv run python scripts/verify.py`. Every check must pass.
6. Open a pull request, let CI pass, and squash-merge it.
7. **With the maintainer's OK only:** tag the merge commit and push the tag:

   ```sh
   git tag -a cb-v<version> -m "ContractBreaker <version>"
   git push origin cb-v<version>
   ```

   Before the first `cb-v*` tag, the maintainer adds `cb-v*` to the `github-pages` environment's deployment tags, or the deploy step fails.

8. **With the maintainer's OK only:** publish a GitHub release from the tag. Attach both evaluation pages and the demo report, and say whether the pass bar was met.

## Pipeline Autopsy

Pipeline Autopsy releases on its own version and tags, `pa-v<version>`. It fits nothing and needs no app database or LLM: a release is [ticket 206](../.wayfinder/206-pa-evaluation.md)'s benchmark on the simulated pipeline, its sealed holdout run once, and ticket 209's worked example.

**Every result is labelled "simulated"** on its page, in the README and in the release notes, which list what the module cannot diagnose before any score. Results on recorded runs (S4.1, since 2026-12-24) are published separately and never pooled with these.

### What a release commits

Under `reports/autopsy/v<version>/`:

- `chinook_daily/` and `chinook_marts/`, one folder for each simulated pipeline (0.1.0 had only the first and no such folder), each with:
  - `development/`: `autopsy_evaluation.json` and `.html`, 21 Failure scenarios at two magnitudes (three for `chinook_marts`) and three seeds, and 15 healthy controls, against pass bar version 1.
  - `holdout/`: the same for the unseen seeds and magnitudes. Run it only at a release, and never before it. If the number disappoints, it is still the number: publish it, and change nothing for this release because of it.
- `recorded/`: `recorded.json`, the runs recorded from a real Airflow, with no pass bar.
- `demo/`: the worked example's `investigation.json` and `investigation.html`.

### Steps

1. Branch from `main`.
2. Set the version in `modules/pipeline_autopsy/pyproject.toml`, then run `uv lock`.
3. **With the maintainer's OK,** since this opens the holdout, write the reports into a new directory:

   ```sh
   uv run python scripts/autopsy_reports.py reports/autopsy/v<version>
   ```

4. Update Pipeline Autopsy's numbers in `docs/USAGE.md`. Publish the results on the website and in the README ([how](#publish-the-results)).
5. Run `uv run python scripts/verify.py`. Every check must pass.
6. Open a pull request, let CI pass, and squash-merge it.
7. **With the maintainer's OK only:** tag the merge commit and push the tag:

   ```sh
   git tag -a pa-v<version> -m "Pipeline Autopsy <version>"
   git push origin pa-v<version>
   ```

   Before the first `pa-v*` tag, the maintainer adds `pa-v*` to the `github-pages` environment's deployment tags, or the deploy step fails.

8. **With the maintainer's OK only:** publish a GitHub release from the tag. Attach both evaluation pages and the demo report. Its first line says that the results are simulated, and what follows says whether the pass bar was met.

## Intent Compiler

Intent Compiler releases on its own version and tags, `ic-v<version>`. It fits nothing. A release is [ticket 409](../.wayfinder/409-ic-evaluation.md)'s evaluation of the front end on Northwind through the pinned local model, its sealed holdout run once, and ticket 410's worked example. It needs Ollama with `qwen3:8b` at its pinned digest, and Northwind and Chinook (the holdout's second database) on a PostgreSQL server or as SQLite copies; it needs no app database.

### What a release commits

Under `reports/intent/v<version>/`:

- `development/`: `intent_evaluation.json` and `.html`, the 40 development cases through the model, beside the reference ceiling and the text-to-SQL baseline, against pass bar version 1.
- `holdout/`: the same for the sealed holdout cases, 30 over Northwind and 30 over Chinook, scored as one set. Run them only at a release, and never before it. If the number disappoints, it is still the number: publish it, and change no prompt for this release because of it.
- `demo/`: the worked example's `plan/`, `report/` and, unless the model refused, `request-plan/`, the Plan the model wrote for ticket 403's Request, never run.

### Steps

1. Branch from `main`.
2. Set the version in `modules/intent_compiler/pyproject.toml`, then run `uv lock`.
3. Write the reports, into a new directory. The script runs the demo first and the holdout last, so a failure cannot waste the holdout's one run:

   ```sh
   uv run python scripts/intent_reports.py reports/intent/v<version>  # databases on DATAFOUNDRY_BENCHMARK_DATABASE_URL
   uv run python scripts/intent_reports.py reports/intent/v<version> --sqlite northwind.db --sqlite-chinook chinook.db
   ```

4. Update Intent Compiler's numbers in `docs/USAGE.md` and the runs in `docs/AI_ENGINEERING.md`. Publish the results on the website and in the README ([how](#publish-the-results)).
5. Run `uv run python scripts/verify.py`. Every check must pass.
6. Open a pull request, let CI pass, and squash-merge it.
7. **With the maintainer's OK only:** tag the merge commit and push the tag:

   ```sh
   git tag -a ic-v<version> -m "Intent Compiler <version>"
   git push origin ic-v<version>
   ```

   Before the first `ic-v*` tag, the maintainer adds `ic-v*` to the `github-pages` environment's deployment tags, or the deploy step fails.

8. **With the maintainer's OK only:** publish a GitHub release from the tag. Attach both evaluation pages and the demo's pages, and say whether the pass bar was met.

## After a release

Between releases a module's version is the next one with a development mark, so that a run made after a release does not report the released number (decision MD-02, 2026-12-23). Once a module's tag is pushed, in a pull request of its own:

1. In the `pyproject.toml` files that release set, set the next minor version with `.dev0`: `0.3.0.dev0` after `0.2.0`.
2. Run `uv lock`.

Leave `DEFAULT_MODEL` alone: it names a file, so the released model still loads. The next release's version step removes the mark.

## Rules

- Commit before writing a release's reports: the version first, and for Schema Archaeologist also the new model files and `DEFAULT_MODEL` before step 6. Each report names the commit it was made from, and `-dirty` after the hash means that code had uncommitted changes.
- A release never retrains to improve a number it reports. A model is fit once, in step 4.
- The pass bar is reported as it is. A release that misses it says so on its first line.
- Stored rows are not migrated. After the first tagged release, readers accept every older `schema_version` ([ticket 010](../.wayfinder/010-persistence.md)).
- Rolling the app database back past migration `0005` after any `analyze` needs a fresh app database: code before `0005` cannot read the stored role claims, and immutability (CLAUDE.md rule 10) forbids deleting them.

## Publish the results

Every module's release does this once its reports are written ([ADR 0023](adr/0023-the-public-site-is-generated-from-release-reports.md)).

1. Add the release to `reports/catalog.json`, after the module's earlier ones: the version, the tag time you plan, a summary, each evaluation's report files, what it is limited by, and its worked examples. Type no result: they are read from the reports. Give a holdout, or say in `no_holdout` why there is none. A holdout that is not independent evidence gets a `caveat`.
2. Remove the module's entry from `development_runs` if this release replaces it, and update the module's `since_release`.
3. If the holdout was opened and the release is then not made, add it to `candidates` instead, with the reason in `limitations`. Its result stays on the scorecard.
4. Run `uv run datafoundry-site`. It writes the site's pages, `reports/scorecard.json` and the README's results, or stops and names what does not agree.
5. Read the module's page and the scorecard in a browser. The worked example on a module's page names its files in `apps/site/src/datafoundry_site/demos.py`: move it to the new release only if the text around it still holds.
6. Commit the generated files with the reports. CI fails when they are out of date.

The tag time must match the tag: correct it in the catalogue if the release slips. A documentation change that needs no release can be published by running the Pages workflow by hand, **with the maintainer's OK only**.
