---
name: DataFoundry reports and review desk
description: Cool paper, white surfaces, ink text and hairline rules in system type; the review desk and the public website on one report kit (ADR 0012, ADR 0023).
colors:
  page: "#f1f3f5"
  surface: "#fcfcfb"
  raised: "#e8ebee"
  ink: "#1d2733"
  ink-2: "#4f5b67"
  muted: "#5f6a75"
  hair: "#dde1e5"
  baseline: "#c3c8cd"
  accent: "#2a78d6"
  link: "#1f62b3"
  good: "#006300"
  critical: "#b8322f"
  serious: "#ec835a"
  focus: "#c2410c"
typography:
  masthead:
    fontFamily: "Segoe UI Variable Display, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "clamp(30px, 4.2vw, 48px)"
    fontWeight: 650
    lineHeight: 1.08
    letterSpacing: "-0.025em"
  headline:
    fontFamily: "Segoe UI Variable Display, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "23px"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Segoe UI Variable Display, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "17px"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "13px"
    fontWeight: 600
    lineHeight: 1.5
    fontFeature: "tnum"
  mono:
    fontFamily: "ui-monospace, Cascadia Mono, SF Mono, Menlo, Consolas, monospace"
    fontSize: "0.92em"
rounded:
  sm: "4px"
  md: "6px"
  pill: "50%"
spacing:
  xs: "8px"
  sm: "12px"
  md: "16px"
  lg: "32px"
  xl: "48px"
  gutter: "clamp(16px, 4vw, 48px)"
components:
  button:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "4px 12px"
    height: "32px"
  button-accept-pressed:
    backgroundColor: "{colors.good}"
    textColor: "#ffffff"
  button-reject-pressed:
    backgroundColor: "{colors.critical}"
    textColor: "#ffffff"
  filter-segment:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "6px 12px"
    height: "34px"
  filter-segment-checked:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.surface}"
  table-wrap:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.md}"
  state-empty:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.md}"
    padding: "20px"
  state-problem:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "20px"
---

# Design System: DataFoundry reports and review desk

## Overview

**Creative North Star: "The Scorecard on Cool Paper"**

Two surfaces share one kit (`reports/kit.css`, byte-identical to the report_kit package copy, ADR 0012). The public website is a Read surface with a layer of its own, described in [The public website](#the-public-website). The local review page is an Operate surface: a desk with runs on the left and the selected run's claims on the right. Both are cool paper with white surfaces, ink text and hairline rules. Status is stated in shape and words, never by colour alone.

The system is flat and typographic. Depth comes from tonal steps (page, surface, raised) and 1px hairlines, not shadows. Type is the system's own, with tabular figures wherever numbers line up. Honesty is the visual stance: a missed check is drawn as plainly as a met one.

Dark mode follows `prefers-color-scheme`; the dark values are their own steps, not inversions.

**Key Characteristics:**
- Role tokens only; text tokens hold 4.5:1 on page, surface and raised.
- System type, no web fonts, tabular figures on numbers.
- 1px hairlines, 6px corners, no shadows.
- Ink is the one strong mark: met squares, confidence fill, checked filter.
- Page rules go in the page stylesheet after the kit; the kit stays unchanged.

## Colors

Cool grey-blue neutrals with one blue accent; green and red appear only as verdict and result signals.

Light / dark values:

### Neutral
- **Page** (#f1f3f5 / #101214): canvas.
- **Surface** (#fcfcfb / #1a1a19): top bar, tables, lists, buttons.
- **Raised** (#e8ebee / #222321): group rows, current run, inline code, skeleton rows.
- **Ink** (#1d2733 / #f0efec): text, met squares, confidence fill, checked filter.
- **Ink 2** (#4f5b67 / #c3c2b7): secondary text, table headers.
- **Muted** (#5f6a75 / #9a988f): separators, read-only dot.
- **Hair** (#dde1e5 / #2c2c2a): rules and table lines.
- **Baseline** (#c3c8cd / #383835): control borders, confidence track, link underline.

### Accent and signals
- **Accent** (#2a78d6 / #3987e5): nav underline on hover and current, `accent-color`.
- **Link** (#1f62b3 / #7fb0f0): links.
- **Good** (#006300 / #0ca30c): Accept pressed, Verdicts-on dot.
- **Critical** (#b8322f / #e66767): missed checks, Reject pressed, error border, failed status.
- **Serious** (#ec835a, both): defined in the kit, unused by either surface.
- **Focus** (#c2410c / #ec835a): focus ring.
- **Wash** (rgba(42,120,214,0.08) / rgba(57,135,229,0.14)): hover and selection.

### Named Rules
**The Shape Before Colour Rule.** Met is a solid ink square, missed an open red square with a diagonal; a Verdict is a pressed button. Colour reinforces and never carries the state alone.

**The Ink Is the Mark Rule.** The strongest fill on a page is ink. Green and red fill only a pressed Verdict.

## Typography

**Display:** Segoe UI Variable Display, Segoe UI, system-ui, -apple-system, sans-serif. **Body:** Segoe UI Variable Text, same fallbacks. **Mono:** ui-monospace, Cascadia Mono, SF Mono, Menlo, Consolas, monospace. No web fonts, no CSP font allowance.

### Hierarchy
- **Masthead** (650, clamp 30px to 48px, 1.08, -0.025em): page h1.
- **Headline** (600, 23px, 1.25, -0.01em): section h2.
- **Title** (600, 17px, 1.3): h3.
- **Body** (15px/1.5): default; tables 14px, lede max 72ch.
- **Label** (600, 12 to 13px): table headers, pane titles.
- **Mono** (0.92em): ids (first 8 characters), commands, tags.

Tabular figures (`tabular-nums`) on every numeric column, tally, version, count and field value.

## Layout

Content max width 1320px, gutter clamp(16px, 4vw, 48px). Sticky top bar (crumbs, data link, then page nav) with scroll padding below it; at 640px and below the bar scrolls away. Sections sit 48px apart. Spacing steps in use: 4, 6, 8, 12, 16, 20, 24, 32, 48px.

The review desk is a grid of a 280px run list (sticky) and a flexible claims pane, 32px gap.

Breakpoints:
- **900px** (review page): desk stacks, run list above claims, static, max 40vh.
- **640px** (kit): top bar static, middle crumbs hidden.

## Elevation & Depth

Flat. No drop shadows. Two inset lines only: the current run (`inset 0 0 0 1px baseline`) and the sticky table header's hairline. Layering is page, surface, raised. Hover is the wash tint.

## Shapes

6px corners on tables, lists, buttons, filter ends and state boxes; 4px on inline code; a 50% dot for the mode indicator. 1px borders in hair or baseline. The check strip is square with no rounding.

## Components

### Check strip
One 10px square per check in its table's order, spaced 14px apart, inline SVG (height 12). **Met** is a solid ink square. **Missed** is an open critical-red square (8.5px, 1.5 stroke) with a diagonal from bottom left to top right. Used beside a tally in words, and in each result cell beside "Met" or "Missed". The text above each table explains both marks. SVGs are `aria-hidden`; the words carry meaning.

### Confidence rule
A 56px by 6px SVG after the number: a 1px baseline track and a 4px ink fill of width value x 56 (minimum 1). Decorative; the figure is the content.

### Segmented filter
Native radios, visually hidden, drawn as one control: 34px high, shared 1px baseline borders, 6px outer corners. Hover is wash; checked is ink with surface text; keyboard focus is the 2px focus ring with 2px offset, raised above neighbours. Each segment carries a count at 75% opacity.

### Claim block
One block per claim at every width, in a bordered list with hairlines between: kind, tier and confidence; the claim; its Evidence as terms and text in the facts grid; then the Verdict pair. The pair is never drawn without the Evidence above it. Nothing scrolls sideways, and the page's tabs wrap.

### Verdict pair (Accept / Reject)
Buttons joined at the edge, 32px high. Hover is wash. Pressed (`aria-pressed`) Accept fills good, Reject fills critical, text white in light and page colour in dark. Focus is the 2px focus ring. Disabled is 55% opacity with not-allowed cursor. While posting, the block drops to 60% and is `aria-busy`. A "by name" label follows a decided claim, 13px ink 2.

### States
- **Loading:** skeleton rows (raised, 36px), pulsing only without reduced motion; `aria-busy`.
- **Empty:** dashed baseline box on surface, ink 2 text, containing the CLI command in `code` that scrolls inside the box.
- **Error:** solid critical border, `role="alert"`, message plus a Retry button.
- **Read only:** top-bar mode dot and words. "Verdicts on" with a good dot, or "Read only: open the page from datafoundry serve to record Verdicts" with a muted dot.

### Run list and nav
Bordered list of runs, current marked `aria-current="true"` with raised fill and an inset line. Page nav items are 14px ink 2 with a 2px underline that turns accent on hover and current.

## The public website

`apps/site/src/datafoundry_site/static/site.css` holds this layer, on top of the kit. The subject is a foundry's assay bench: five tools, each with its maker's stamp, and test results stamped on what leaves the shop.

### Color
- **Steel** (#16212e, plate #213143, line #54697f): the opening band of a page, in light and dark. Nowhere else.
- **Temper colors**, one for each module, the shades steel turns as it is heated. They mark stamps, bars and lines, and never text.

| Module | Light | Dark and on steel | Stamp outline |
| --- | --- | --- | --- |
| Schema Archaeologist | #a87600 | #c18e1f | Hexagon |
| Data Mirage | #b5304a | #dc4f68 | Square |
| Intent Compiler | #5b3fb8 | #7d5fe6 | Diamond |
| ContractBreaker | #2f86d8 | #45a5ea | Octagon |
| Pipeline Autopsy | #0b7a55 | #1f9468 | Circle |

The set is checked for color-vision deficiency against both surfaces. The outlines differ, so color is never the only cue.

### Type
Headings use Bahnschrift, then DIN Alternate and the kit's display face: engineering lettering that is already on the reader's machine. Text and figures stay in the kit's faces. h1 is clamp(38px, 5.4vw, 72px), h2 clamp(27px, 3vw, 38px), h3 20px, body 16px.

### Parts
- **Bench** (front page): five plates on one base. A line is data one module hands to another, and ContractBreaker has none. Pointing at a plate, or focusing it, traces its lines and says them in words.
- **Versus bars:** the module in its color and the simpler answers in grey, on one 0 to 1 scale, also when the simpler answer wins.
- **Gauge:** a rate, its 95% interval and the bar it is held to, on one line. Words beside it say when there are too few cases to be sure.
- **Certificate** (scorecard): one release, its sets side by side, each with its checks behind a disclosure. An unreleased run has a hatched edge.
- **Tabs, slider, filter and compare** are added by `site.js`. Without it every panel is open and the controls are absent.

### Limits
A picture on the site is drawn from a report file by `demos.py`. If the file no longer supports what the page says, the build fails. Do not add an illustration that looks like a result.

## Do's and Don'ts

### Do:
- **Do** use kit role tokens (`--surface`, `--ink`, `--hair`) and add page rules in the page stylesheet after the kit.
- **Do** pair every status colour with a shape or word.
- **Do** keep both surfaces CSP-clean: no inline `style` attributes, no `style` props, no `<style>` elements; bars and strips are inline SVG with presentation attributes (`x`, `y`, `width`, `height`, `d`) and classes only.
- **Do** keep the website's CSP (`default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'`), and keep every page complete without the script.
- **Do** render names from untrusted sources as text only.
- **Do** use `tabular-nums` for any number that sits in a column.

### Don't:
- **Don't** add web fonts, or any asset from another origin.
- **Don't** add shadows, gradients or corners above 6px.
- **Don't** edit `kit.css` or its package copy for one page's needs.
- **Don't** use colour alone for met or missed, or for a Verdict.
- **Don't** draw pass or fail with green fills; met is ink.
