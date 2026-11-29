# Use uv workspaces instead of Poetry

The blueprint planned Poetry. We use uv workspaces instead: one `uv.lock` for the whole repo, members that depend on each other through `workspace = true`, and the Python version pinned by uv rather than taken from the machine. Poetry has no native workspace feature, so a multi-package repo would need third-party plugins or a lockfile per package.

## Consequences

- The whole workspace shares one `requires-python`, pinned to 3.13. A member that needs a different Python cannot join.
- Members are not import-isolated. A member can import a dependency declared only by another member, so module boundaries are enforced by review and tests, not by the tool.
- uv is still 0.x and makes no lockfile-format stability promise. Pin the uv version in CI.

Source: `.wayfinder/002-tooling-landscape.md`, `.wayfinder/006-phase1-stack.md`.
