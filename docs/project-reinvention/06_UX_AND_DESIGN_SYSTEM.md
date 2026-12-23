# 06. UX and design system

All designs here are **Recommended**. The current state was rendered during the audit with real analyses of Chinook and Northwind, at 375, 1,024 and 1,440 px.

## Where it stands (Verified)

**Works well.** One clean visual language shared with the reports. Light and dark. A skip link, labelled groups, real tables, visible focus. Loading, empty and error states. At 375 px each claim becomes a readable block. A strict content policy with no inline code.

**Does not work.**

| Problem | Evidence |
|---|---|
| Verdicts without Evidence | Four columns; no link or expandable row; the API's Evidence is unused (F-02) |
| The queue starts with what needs least thought | Findings at 1.00 first; Relationships at 0.64 far below |
| Reject is cut off at 1,024 px | The claim rows become blocks only at 600 px and below, so the table does not fit between that and about 1,100 px |
| Lists are dead ends | Datasets, Investigations and Plans show rows with no links, though detail endpoints exist |
| Full identifiers dominate | `DESIGN.md` says to show the first eight characters; the lists show all 36 and push results off-screen |
| Awkward generated text | "fixes 4 other columns … in all but 0 of 830 rows" |
| No ContractBreaker, no evaluation results | F-19 |

## Principles

1. **The claim, its grounds, then the button.** In that order, on one screen.
2. **Order by doubt.** Put first what a person's answer changes most.
3. **Always say what is missing.** Capped searches, blind detectors and unmeasured values are content, not footnotes.
4. **Names before identifiers.** Show the source, the time and the headline; keep the identifier short and copyable.
5. **Shape before colour.** An existing rule of `DESIGN.md`, kept.
6. **Nothing dangerous looks routine.** A step that writes a file or runs a Plan shows what it will do and where.

## Information architecture and navigation

Navigation follows the person's work, not the list of modules.

| Now | Proposed | Holds |
|---|---|---|
| (none) | **Overview** | Sources, what needs review, latest executions |
| Sources | **Sources** | Register hints, Snapshots, runs of each source, the schema graph |
| Review | **Review** | Claims, Suspects and Violations that wait for a decision |
| Datasets | **Synthetic data** | Datasets and their report |
| Plans | **Intents** | Builder, Plans, PlanRuns |
| Investigations | **Investigations** | Investigations and Incidents |
| (none) | **Contracts** | ContractRuns and Violations |
| Runs | **History** | All executions, one shape (`C6`) |
| (none) | **Quality** | The scorecard (`C7`) |

Nine items is the limit of a flat bar. On narrow screens the bar scrolls, as it does today. Settings is a link in the header, not a section.

**Addresses.** Keep the hash routes and give every item one: `#sources/<id>`, `#review/<run>/<claim>`, `#datasets/<id>`. A copied address must open the same item.

## Journeys

| Journey | Path | Now | Target |
|---|---|---|---|
| First look | Overview, one source, first claim | Empty page with CLI hints | Seeded by `datafoundry demo`; first Verdict in under ten minutes |
| Review a source | Overview, Review, claim, decide, next | No grounds to decide on | Decide with the keyboard, Evidence always in view |
| Make a copy | Source, Synthetic data, report | CLI, then an identifier in a list | Copyable command with the right run, then a linked report |
| Explain a failure | Investigations, one, Suspect, Evidence | CLI report file | Coverage, ranking, lineage graph, decision |
| Check a service | Contracts, run, Violation | CLI only | Shortest history and a command to replay it |
| Ask for data | Intents, builder, Plan, approve, result | CLI only | Form with known joins; approve what is shown |

**The page does not start long jobs** (see background work in [05](05_TARGET_ARCHITECTURE_AND_INTEGRATION_CONTRACTS.md)). Where a next step needs the CLI, show the complete command with a copy button. This is honest, cheap and fits the audience.

## Application shell

```text
+--------------------------------------------------------------------------+
| DataFoundry / northwind / Review                 Verdicts on  | Settings |
| Overview Sources Review Synthetic Intents Investigations Contracts ...    |
+------------------+-------------------------------------------------------+
| Context list     | Title, source, time, short id                          |
| (sources, runs   | Headline and gaps                                      |
|  or claims)      |-------------------------------------------------------|
|                  | Main content                                           |
|                  |                                                        |
+------------------+-------------------------------------------------------+
```

The shell, sizes and tokens stay as in `DESIGN.md` (main only): 1,320 px maximum width, a 280 px context list, 6 px corners, system fonts.

## Screens

Every screen shares these states unless it says otherwise. **Loading:** skeleton rows, never a spinner alone. **Empty:** one sentence and the command that fills it. **Error:** what failed, whether anything was saved, the trace identifier. **Partial:** a band above the content that lists the gaps.

### Overview (dashboard and workspace)

- **Goal.** Know what exists and what to do next.
- **Primary information.** For each source: last Snapshot and run, claims waiting, coverage gaps, datasets. Below: the last ten executions of any kind.
- **Actions.** Open the review queue; copy the next command.
- **Visualization.** None beyond counts. No decorative charts.
- **Empty.** The three commands of the first journey, `datafoundry demo` first.
- **Partial.** A source whose last run was interrupted is marked.

### Source registry and source

- **Goal.** See registered sources and the state of each.
- **Primary information.** Name, kind, host without credentials, Snapshots, runs, size when known.
- **Actions.** Copy `source add`; open a run; compare two runs.
- **Error.** "Cannot connect" is shown per source and never blocks the list.
- **Safety warning.** A remote MySQL source: "The server's certificate is not verified" (F-18). Any server source: "Use a read-only role on a copy".

### Schema discovery

- **Goal.** Understand the tables.
- **Primary information.** Tables with Role, rows, Keys and links; one table's columns with type, share of nulls, distinct values, minimum and maximum.
- **Actions.** Filter; open a Relationship; export DDL, DBML or Mermaid of accepted claims.
- **Visualization.** The graph below, plus the table list, which is always available as the accessible equivalent.
- **Partial.** "200 of 1,340 column pairs were checked as composite Keys".
- **Safety warning.** Minimum and maximum are real values; hide them behind a switch that is off when the page is shared on screen.

### Relationship exploration

- **Goal.** See how tables connect and how sure each link is.
- **Primary information.** A graph of tables and links. Declared: solid double line. Accepted: solid. Selected: solid thin with its score. Undecided: dashed. Rejected: hidden, with a count.
- **Actions.** Focus on one table and its neighbours, which is the default above 30 tables; open a link's Evidence.
- **Visualization.** The Cytoscape build already shipped inside run reports (Verified, `templates/vendor`). No new library.

### Review

The most important screen. Master and detail on wide screens; one claim at a time on narrow ones. The sketch is an illustration: the layout is the proposal, and its numbers are placeholders.

```text
| Queue, by doubt      | orders (ship_via)  ->  shippers (shipper_id)       |
| > orders.ship_via .64| Selected, 0.64. Undeclared.                        |
|   territories ... .64|                                                     |
|   employees ... .41 ?| For                         Against                 |
|   ...                | all 830 values are found    names differ            |
|                      | types match                 small parent: 6 rows    |
| Keys  Links  Findings|                                                     |
|                      | Other options it beat: region (region_id) 0.03      |
|                      | Sample: 3 of 3 values shown     [show values]       |
|                      | Note [__________________]                           |
|                      | [Accept a]  [Reject r]  [Skip s]                    |
```

- **Goal.** Reach a justified decision quickly.
- **Primary information.** The claim in words, tier and score, signals for and against ordered by contribution, rivals, counts.
- **Actions.** Accept, reject, skip, note; keys `a`, `r`, `s`, `j`, `k`. Undo within the session records a second Verdict, since records are never deleted.
- **Order.** Undecided and mid-range Relationships first, then Keys, then Findings. Findings are a separate list, because "accept" means something else for them: "yes, this is a problem".
- **Text.** Signals in words made by code: "all 830 values of ship_via exist in shippers". Raw feature names are one click further.
- **Empty.** "Nothing waits. 10 accepted, 2 rejected." with the export command.
- **Safety warning.** On reject: "This link will not be proposed again in later runs of this source."

### Synthetic data: configuration

- **Goal.** Prepare a run of `generate` without knowing its flags.
- **Primary information.** The chosen run, tables, scale, seed, generator, output kind, expected memory from row counts.
- **Actions.** Copy the command. The page does not run it.
- **Safety warnings.** "Not a privacy guarantee." The `dp` option is labelled as an experiment. The output path must not exist.

### Fidelity and privacy report

- **Goal.** Decide whether this copy is fit for a purpose.
- **Primary information.** Five separate answers: valid, alike in one column, across columns, across tables, not a copy of anyone. Each with its measure, bar and interval.
- **Visualization.** Overlaid distributions for one column at a time; a list of the ten worst columns first. No overall score.
- **Partial.** "Privacy was not judged for 12 tables with under 125 held-out rows."
- **Safety warning.** Labels of common values are real (ADR 0008).

### Investigations

- **Goal.** Know where to look first.
- **Primary information.** What could not be judged, then Suspects with what deviated, by how much, compared with which runs.
- **Actions.** Accept or reject a Suspect; open an earlier Investigation of the same Incident.
- **Visualization.** The lineage graph from the existing report, the path from Suspect to symptom marked; a small run-over-run line for each measure.
- **Partial.** "Only 3 of 6 failure classes could be checked: these events carry no row counts."
- **Safety warning.** "Look here first" is the wording. A banner names simulated runs.

### Contract testing

- **Goal.** Understand and repeat a Violation.
- **Primary information.** Run: contract, operations covered, Violations by check. Violation: expected and observed, outcome class, shortest history as numbered requests.
- **Actions.** Copy the replay command; accept or reject; download the regression test.
- **Partial.** Counts of results not attempted, with reasons.
- **Safety warning.** The target's address and the methods used are always shown. Credentials never are.

### Intent compilation

- **Goal.** Turn a need into an approved Plan and trust the result.
- **Primary information.** Three parts side by side: the form; a plain reading made by code; the Plan with its SQL.
- **Actions.** Choose tables and joins; add filters and measures; describe in words, which fills the form; validate; copy the approve and run commands. Approving in the page is a later step and needs the threat model updated first.
- **Error.** Rule codes in words, next to the field they concern.
- **Safety warnings.** "This join is not in the reviewed graph." "This join may multiply rows" (the rule exists). A Plan drafted by a model says so.
- **Partial.** When Ollama is absent the words box is replaced by one line. Everything else works.

### Execution history

- **Goal.** Find any past execution.
- **Primary information.** Time, kind, subject, status, headline, gaps, code version.
- **Actions.** Filter by kind and source; open; compare two runs of one source.
- **Partial.** `interrupted` runs are listed, not hidden.

### Evidence exploration

- **Goal.** Follow a result back to its observations.
- **Primary information.** The chain: output, Plan or dataset, graph item, claim, features, counts.
- **Actions.** Copy as JSON; copy the link.
- **Note.** This is a panel that opens from any result, not a separate section.

### Evaluation results (Quality)

- **Goal.** Judge the tool.
- **Primary information.** One row for each measure: value, interval drawn against the bar, decision (met, missed, undecided), evidence kind, dataset version, date.
- **Visualization.** Interval bars on a common 0 to 1 scale with the bar as a line. Undecided is drawn as an interval that crosses it.
- **Actions.** Open the published report.
- **Rule.** Simulated and development results may not be shown beside holdout results without their label.

### Settings

- **Goal.** See the configuration. It is read-only in the page.
- **Primary information.** App database (host and name only), Ollama state and pinned models, storage sizes, migration level, code version and commit.
- **Safety warning.** A migration that is not applied is stated with the command. The page never runs it.

## Evidence visualization

| Evidence | Form |
|---|---|
| Confidence | Number and bar, always with the tier in words |
| Contributions | Two short lists, for and against, strongest first |
| Containment | "830 of 830 values found" |
| Rivals | List with scores and the signal that decided |
| Deviation | Value against the healthy range |
| Interval | Bar with a line for the threshold |
| Nothing measured | A dash and the reason, never a zero |

## Components

Reuse the shared report kit (`packages/report_kit`, `kit.css`). Existing: tables, tallies, status marks, segmented filters, skeleton rows, buttons. **To add, six only:** claim detail, for-and-against list, interval bar, gap band, command with copy button, short identifier with copy. Each needs its keyboard behaviour and four states before it is used twice.

Do not add a component library. The page has two runtime dependencies, and that is a strength.

## Visual language

`DESIGN.md` on `main` is canonical: "Scorecard on Cool Paper". Neutral page, ink as the strongest mark, blue as the only accent, green and red only for results. This audit recommends **no change of style**. The problem is content.

Additions to that file when built: dashed line and hollow mark for undecided; a striped band for gaps; the words `simulated`, `development`, `holdout` and `recorded` as plain labels.

## Accessibility

Target: WCAG 2.2 level AA.

| Item | State |
|---|---|
| Text contrast | Ink on page 13.6:1 light and 16.3:1 dark (computed). Accent blue is 4.0:1 on the page and is used only for lines, not text |
| Target size | Buttons are 63 by 32 px (measured); above the 24 px minimum |
| Meaning by colour alone | Avoided by an existing rule |
| Keyboard | Review works by Tab; the single-key shortcuts proposed above need an off switch (WCAG 2.1.4) |
| Graphs | Each needs a table with the same content |
| Screen readers and zoom | **Uncertain.** Not tested. Test with NVDA and at 200% and 400% zoom |
| Live updates | Announce "Saved" after a Verdict |

## Responsive behaviour

| Width | Behaviour |
|---|---|
| Under 600 px | One column; claims as blocks (exists) |
| 600 to 1,100 px | **Fix first.** Use blocks, or a list with a detail panel; no horizontal scroll for an action |
| Over 1,100 px | List and detail side by side |

Reports must also print, since they are sent to others.

## Validation criteria

1. A decision control never appears unless its Evidence is on the same screen. Tested in the browser.
2. At 375, 768, 1,024 and 1,440 px, every button in a row is fully visible. Tested in the browser.
3. Every list row links to a detail address, and reloading that address shows the same item.
4. The first undecided claim is reachable from Overview in two clicks.
5. An automated accessibility check reports no serious issue in light and dark.
6. The content policy is unchanged and the console shows no error.
7. Two or three people who did not build it complete the ten-minute journey while being watched. Record where they stop. This is the only test that can show whether the design works.
