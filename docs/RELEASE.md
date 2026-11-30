# Releasing

A release is a tag on `main` plus the artifacts that let anyone check its numbers without retraining (tickets 008 and 011). Only the maintainer tags and publishes.

## What a release commits

Under `reports/v<version>/`, which GitHub Pages serves (ticket 014):

- `evaluation.json` and `evaluation.html`: the leave-one-database-out evaluation of all five benchmarks on PostgreSQL, with dirty variants and the ablation.
- `holdout.json`: the one evaluation of the sealed CTU Financial holdout, with the shipped model.
- `latency.json`: TPC-H SF1 analyzed on SQLite and on PostgreSQL, with each phase's time and the row counts. The TPC-H fold model scores it.
- `pagila-clean/` and `pagila-dirty/`: `run.json` and `run.html` for stripped Pagila and its dirty variant. Both are scored by the Pagila fold model, so their confidences match the held-out Pagila numbers.
- `demo.gif`: the README's demo (ticket 009, steps 3 and 6), recorded from the clean Pagila report and the evaluation page.

Under `modules/schema_archaeologist/src/schema_archaeologist/scoring_models/`:

- `sa-model-<version>.json`, trained on all five benchmarks.
- `sa-model-<version>-without-<database>.json`: the five fold models, from the same `eval` run.

## Steps

1. Branch from `main`.
2. Set the version in the three `pyproject.toml` files (root, `apps/cli`, `modules/schema_archaeologist`), then run `uv lock`. The algorithm version, and so every model's version, comes from it. Leave `DEFAULT_MODEL` pointing at the previous model for now: `eval` loads it.
3. Start PostgreSQL (`docker compose up -d`) and set `DATAFOUNDRY_BENCHMARK_DATABASE_URL` and `DATAFOUNDRY_TEST_DATABASE_URL` to its maintenance database.
4. Run the evaluation, into a new directory:

   ```sh
   uv run datafoundry eval --engine postgresql --out reports/v<version>
   ```

5. Move `sa-model-<version>.json` and the five `-without-` files from that directory into `scoring_models/`, `git rm` the previous release's model files (the prior stays), and point `DEFAULT_MODEL` in `infrastructure/models.py` at the new file.
6. Write the sample reports with the Pagila fold model:

   ```sh
   uv run python scripts/sample_reports.py reports/v<version>
   ```

   Then record the demo GIF from them. The script drives the installed Microsoft Edge through Playwright and encodes with [gifski](https://github.com/ImageOptim/gifski); neither is a project dependency, so get the gifski binary from its GitHub release and check its sha256 against the release's.

   ```sh
   uv run --with playwright python scripts/demo_gif.py reports/v<version> <path to gifski>
   ```

7. Time TPC-H SF1 on both engines with the TPC-H fold model. The first run generates SF1, which is never committed: about 1 GB in the benchmark cache, and a database on the server.

   ```sh
   uv run python scripts/latency.py reports/v<version>/latency.json
   ```

8. Evaluate the sealed CTU Financial holdout, once, with the shipped model. Do this only at a release, and never look at the holdout before it. If its number disappoints, it is still the number: publish it, and do not change the model for this release because of it.

   ```sh
   uv run python scripts/evaluate_holdout.py reports/v<version>/holdout.json
   ```

   The holdout is dumped once, before the first release that evaluates it. CTU serves Financial only from its public MariaDB server, so the maintainer runs `scripts/dump_holdout.py` with the published guest password in `CTU_RELATIONAL_PASSWORD`. The script writes a SQLite file with the source's declarations to `<DATAFOUNDRY_BENCHMARK_DIR>/holdout/`, and the holdout's pin and derived ground truth to `evaluation/holdout/ctu_financial/`. It prints no table or column name. It refuses to run a second time. The file is never committed: a later release needs the same file, matched by its sha256.
9. Update the "Current numbers" in `docs/EVALUATION_STRATEGY.md`, the `EXPECTED` guards in `scripts/verify.py` that moved, and the README's links to the release's pages.
10. Run `uv run python scripts/verify.py` against PostgreSQL. Every check must pass.
11. Open a pull request, let CI pass, and squash-merge it.
12. **With the maintainer's OK only:** tag the merge commit and push the tag:

    ```sh
    git tag -a sa-v<version> -m "Schema Archaeologist <version>"
    git push origin sa-v<version>
    ```

    Pushing the tag runs `.github/workflows/pages.yml`, which publishes `reports/` to GitHub Pages. The `github-pages` environment only deploys from branch `main` and tags matching `sa-v*` (a repository setting, added 2026-11-30 after the `sa-v0.2.0` run was rejected). A tag outside that pattern fails at the deploy step.

13. **With the maintainer's OK only:** publish a GitHub release from the tag. Attach the evaluation page and the sample reports, and say whether the pass bar was met.

## Rules

- A release never retrains to improve a number it reports. A model is fit once, in step 4.
- The pass bar is reported as it is. A release that misses it says so on its first line.
- Stored rows are not migrated. After the first tagged release, readers accept every older `schema_version` ([ticket 010](../.wayfinder/010-persistence.md)).
