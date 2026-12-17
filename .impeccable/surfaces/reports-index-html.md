---
version: 1
slug: "reports-index-html"
primary_target: "reports/index.html"
related_targets: ["reports/site.css"]
---

## Mode

Read. The visitor is a reviewer who came to learn how each release did, and to open its evidence.

## Direction contract

- **THESIS:** The release index is a scorecard. Every release's pass-bar checks are shown with their bars and measured values, and every miss sits where the reader looks for the result. It refuses the category default: a link directory with a sentence of caveats above each table.
- **OWN-WORLD:** The world is the report kit's established world (ADR 0012), so the reader moves to the release pages without a seam. It has:
  - cool paper and white surfaces, ink text and hairline rules;
  - system faces with tabular figures;
  - sticky table headers;
  - light and dark modes.

  The component language is the inspection certificate. Each release has a header of plain fields (tag, date, bar version, benchmark) and a checks table, and the result column is marked. The signature move is the check strip: one square per check. A met check is an ink square. A missed check is an open square in the critical red with a diagonal. The squares are in the checks table's order, and they appear in two places: the scorecard and each result cell.
- **STORY:** In the first viewport the reader sees that five releases of four modules each missed at least one check, and which ones. They believe the numbers, because the bars and values come straight from the release JSON. Then they open an evaluation page or a worked example.
- **FIRST VIEWPORT:** From top to bottom:
  - The kit top bar: the brand crumbs and a "Source on GitHub" link.
  - The masthead: the h1 "Release reports" and two sentences of thesis.
  - The scorecard table. Each release is one row: the release, the date it was tagged, its check strips with "n of m met", and its misses named in words.

  At 1280×800 the whole scorecard is visible. Each release name links to its certificate below.
- **FORM:** A scorecard index with drill-down certificates. The lead is position 6 on my grounded list of seven: "scorecard index + drill". It is fused with position 2, "certificate per release", as the drill targets. seed:3d8905bd73f09472
- **FINISH:** "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"

## Constraints

- CSP meta: `default-src 'none'; style-src 'self'; img-src 'self'`. No script and no inline style, so the strip is inline SVG with presentation attributes only.
- Released pages, `kit.css` and its package copy stay unchanged. The page's own rules go in `reports/site.css`, linked after the kit.
- Every number comes from `reports/**/{evaluation,holdout,mirage_evaluation,contract_evaluation,intent_evaluation}.json` as published.
