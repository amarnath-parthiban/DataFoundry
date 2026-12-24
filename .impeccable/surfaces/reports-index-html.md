---
version: 2
slug: "reports-index-html"
primary_target: "apps/site/src/datafoundry_site/templates/index.html.j2"
related_targets: ["apps/site/src/datafoundry_site/static/site.css", "apps/site/src/datafoundry_site/templates/scorecard.html.j2", "reports/index.html"]
---

## Mode

Read. The visitor is an engineer, or somebody deciding whether to hire or work with one. They came to learn what DataFoundry is, and then to check whether its claims hold.

Version 1 made this page a scorecard of the releases. That scorecard is now `scorecard.html`, and this page introduces the platform (ADR 0023).

## Direction contract

- **THESIS:** Five tools on one bench, for data systems somebody else left. The page shows real connections and real results, the lost comparisons included. It refuses the category default: a claim, three feature cards and a row of large numbers.
- **OWN-WORLD:** A foundry's assay bench. Each module has a maker's stamp with an outline of its own and one temper color. Test results are check squares, solid when met and open when missed. `DESIGN.md` has the tokens.
- **STORY:** The questions that come with inherited data, how far a quick answer gets on each, one database taken through four modules, the modules, what is connected and what is not, the choices and their costs, the results, and how to run it.
- **FIRST VIEWPORT:** The headline, two sentences, two actions and the bench: five plates on one base, with a line for each kind of data one module hands to another.
- **FINISH:** Checked in light and dark at 360, 768 and 1280 px, with the keyboard, without the script, and by an axe scan, all in `apps/site/tests`.

## Constraints

- CSP meta: `default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'`. No inline style or script. Bars and strips are inline SVG with presentation attributes only.
- Released pages, `kit.css` and its package copy stay unchanged. The site's own rules go in `site.css`, linked after the kit.
- Every number comes from a report file through `results.py` or `demos.py`. Type none by hand.
