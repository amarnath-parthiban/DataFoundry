# Wayfinder tracker (local markdown)

Each file is one issue. Each map owns a block of a hundred ids, and every other file is a child ticket of the map its `parent` names: `000-map.md` is the foundation and Schema Archaeologist map, `100-data-mirage-map.md` the Data Mirage map, `200-pipeline-autopsy-map.md` the Pipeline Autopsy map, `300-contractbreaker-map.md` the ContractBreaker map, `400-intent-compiler-map.md` the Intent Compiler map (open).

Ticket frontmatter:

- `id`: the issue id (the filename prefix).
- `title`: the name to use when referring to it.
- `labels`: `wayfinder:map`, or exactly one of `wayfinder:research|prototype|grilling|task`.
- `status`: `open` or `closed`.
- `assignee`: who has claimed it. Empty means unclaimed.
- `parent`: the map id.
- `blocked_by`: ids that must be closed before this ticket is unblocked.

**Frontier** = tickets that are `open`, have no `assignee`, and whose `blocked_by` tickets are all `closed`.

**Claiming** a ticket = setting `assignee` before starting work.

**Resolving** a ticket = appending a `## Resolution` section, setting `status: closed`, and adding a line to the map's "Decisions so far".

## Beyond the maps

Maps `000`, `100`, `200` and `300` are closed; map `400` is open. Work after them is tracked as GitHub issues (#36 onward). An issue labelled `needs-decision` is settled here first, as a ticket under its module's map or a new map, and its Resolution links the issue. A feature a map rules out of scope becomes an issue in the "Planned for later" milestone, linked from the map's Out of scope line.
