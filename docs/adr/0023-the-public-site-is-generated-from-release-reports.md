# 23. The public site is generated from release reports

Date: 2026-12-24. Status: accepted by the maintainer on 2026-12-24, after the site was built and published (#268). It extends [ADR 0012](0012-shared-report-kit.md) and changes nothing about the report pages.

## Context

GitHub Pages serves `reports/` as it is ([ticket 014](../../.wayfinder/014-repo-skeleton.md)). Its front page was one hand-written file, and each release added its numbers to it, to the README and to other documents by hand. Two copies had already drifted: the README still presented Schema Archaeologist's 0.2.0 holdout as sealed after it was retired, and gave Pipeline Autopsy's healthy controls for one set only.

The site also has to grow. It should explain the five modules, show their results side by side, and draw worked examples from recorded runs. That is too much to keep right by hand.

## Decision

- **One catalogue.** `reports/catalog.json` is the only hand-written record of a release: its tag time, a summary, its limitations, and the report file of each evaluation. It holds no result. It also lists development runs of `main`, and versions that were scored on a holdout and then not released, so a failed attempt stays visible. Pydantic models check it, and refuse an unknown field, a missing file, a release without a stated limitation, a holdout that is neither given nor explained, and releases out of order.
- **Results are read, not typed.** `apps/site` reads each evaluation's own JSON. It refuses a report whose split, evidence or version is not what the catalogue says, or whose verdict contradicts its checks.
- **The output is committed.** `uv run datafoundry-site` writes the pages, `reports/scorecard.json` and the block of results in the README. `--check` exits 1 when a committed file differs from what the reports give, and a test runs the same comparison in CI. Pages keeps publishing `reports/` with no build step.
- **Plain files.** The generator uses Jinja2 and the report kit, which the repository already has. The pages use one stylesheet and one script, both served from the site. They work without the script. The Content-Security-Policy allows same-origin files only.
- **The site imports no module.** An import contract limits it to `report_kit`. It sees what a reader of the published files sees, so a change inside a module cannot alter a past release's page.
- **No overall score.** The scorecard shows each check as met or missed, with its interval where the measure is a rate. Different modules' measures are never added or averaged.

## Alternatives

- **A site framework (Astro, Docusaurus) or the existing React app.** Each adds a build to the Pages workflow and a second toolchain that has to read the same Python-made reports. Nine pages do not need it.
- **Reading the reports in the browser.** The pages would need the script to show any result, and a damaged report would fail in front of a visitor instead of in CI.
- **Keeping the front page by hand, with a test on its numbers.** The test would need the same readers as the generator, and the text would still be copied.

## Consequences

- A release adds one entry to `reports/catalog.json` and runs one command ([release steps](../RELEASE.md#publish-the-results)). A result that is wrong on the site is wrong in the report.
- Generated files appear in diffs. Review the templates and the catalogue, and let the check compare the rest.
- A module that changes its report format needs its reader in `results.py` changed too. The reader fails until it is.
- The site's look is its own layer over the kit. Published report pages keep the look they were published with.
