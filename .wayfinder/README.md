# Wayfinder tracker (local markdown)

Each file is one issue. The map is `000-map.md`; every other file is a child ticket of it.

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
