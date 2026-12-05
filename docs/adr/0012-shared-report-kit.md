# 12. Report pages share one kit in `packages/report_kit`

Date: 2026-12-04. Status: accepted.

## Context

All three modules write offline HTML pages: Schema Archaeologist's run, diff and evaluation pages, Data Mirage's dataset page, and Pipeline Autopsy's investigation and evaluation pages. Each module carried its own copy of the design tokens, and the copies had drifted: three focus colours, two `--baseline` greys, page widths from 1120px to 1440px, and Pipeline Autopsy's pages had their own palette and fonts. No page had navigation beyond a skip link, so a long page (the dataset report, an evaluation with 108 cases) could only be scrolled. The muted text grey held 3.3:1 on the page background, under the 4.5:1 that body text needs.

## Decision

The shared look and navigation become the second shared package, `packages/report_kit`. It holds `kit.css` (the tokens, the page chrome, tables and print rules) and `kit.html.j2` (the `topbar` and `footer` macros), and `report_kit.environment()` builds each writer's Jinja environment so a template can import the macros and inline the CSS as `kit_css`. A module's own stylesheet comes after the kit's and adds only what that page draws.

Every page gets the same chrome: a top bar that names DataFoundry, the module and the page, links to the JSON written beside the page, and lists the page's sections; a skip link; and a footer with a link back to the top. The chrome holds no script, so the diff, investigation and autopsy evaluation pages stay scriptless with `default-src 'none'`. It links only to anchors on the page and to the one data file beside it, so it adds no network fetch and no way off the page's folder. Long tables scroll inside their frame with the header row kept in view, and the print rules drop the chrome and the scroll frames.

`reports/index.html` is served as is by GitHub Pages, so it links a copy of the stylesheet, `reports/kit.css`; a test fails when the copy and the package differ. Release pages already published keep the look they were published with.

## Consequences

- One copy of the tokens: a contrast fix or a colour change reaches every page.
- Modules depend on `report_kit`; it imports no module and no app (an import-linter contract), and Jinja2 stays out of the modules' cores.
- Tests that held a page to no links at all now allow in-page anchors and the page's own JSON file, and nothing else.
