---
version: 1
slug: "apps-web-src-main-tsx"
primary_target: "apps/web/src/main.tsx"
related_targets: ["apps/web/src/app.css"]
---

## Mode

Operate. The visitor is the person running `datafoundry serve` on their own machine. They came to review inferred claims and record Verdicts, and to look up records.

## Direction contract

- **THESIS:** The page is a review desk. It opens on the latest run's claims that have no Verdict yet, beside the list of runs. Every claim shows its confidence, and Accept and Reject sit in the row. Records are browsed in secondary tabs. It refuses the category default: an admin page of stacked raw tables with a button column.
- **OWN-WORLD:**
  - **Palette and type:** the report kit's tokens and type, imported from `packages/report_kit`. The page and the offline reports read as one product.
  - **Components:** standard web controls throughout. These are the kit top bar, tabs in the page nav, a run list of buttons with the current one marked, a segmented filter of radio buttons, and sticky-header tables in the kit's frame.
  - **Signature move:** the confidence rule, a 56-pixel hairline track with an ink fill to the claim's confidence. A Verdict's state is shown by a pressed button, not by colour alone.
- **STORY:**
  - The user sees at once whether Verdicts can be posted. With the page's token the status reads "Verdicts on"; on the dev server it reads "Read only".
  - They see which run they are on and how many of its claims are still open.
  - They accept or reject in place. The row updates, and the claim leaves the "No Verdict yet" filter.
- **FIRST VIEWPORT:**
  - **Top:** the kit top bar with the brand crumbs and the status, then the tabs: Review, Sources, Runs, Datasets, Investigations, Plans.
  - **Review tab:**
    - a 280-pixel run list on the left: the source, the start of the ID, the status, and its claim counts by kind;
    - the claims on the right: a heading with the source and run, counts by kind, the filter, then the table.
  - **Narrow screens:** below 900 pixels the run list stacks above the claims.
- **FORM:** A review-queue-first desk in master-detail form. The lead is position 4 on my grounded list of seven: "review queue first". It is fused with position 3, "master-detail runs and claims", and position 1, "tables per collection", which are the secondary tabs. seed:ed96bded166a5025
- **FINISH:** "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"

## Constraints

- **CSP:** `script-src 'self'; style-src 'self'`. That means no inline style attributes, no `style` props, and no `<style>` elements. Bars are SVG with presentation attributes.
- **Untrusted names:** names come from untrusted sources and are rendered as text only.
- **Every state shown:**
  - loading, as skeleton rows;
  - empty, with the CLI command that fills it;
  - error, with recovery;
  - posting, with the buttons disabled;
  - read only, with a reason.
