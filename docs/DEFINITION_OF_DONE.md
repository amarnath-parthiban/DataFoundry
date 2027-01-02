# Definition of done

A change is done when all of these hold. CI checks the first four.

1. `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` (strict) pass.
2. `uv run lint-imports` passes: no new boundary violations, and no contract loosened without an ADR.
3. `uv run pytest` passes, including `postgres` tests against a real PostgreSQL.
4. New logic has tests: a branch, loop, parser, scoring rule or adapter gets at least one, and pure domain logic gets a Hypothesis property where an invariant exists.
5. Operations from the event catalogue in `.wayfinder/013-events-and-execution-ids.md` emit their events. Nothing logs argv, connection URLs, sample values or row data.
6. New domain vocabulary is in `GLOSSARY.md`, and existing terms are used as defined there.
7. A hard-to-reverse architectural choice has an ADR in `docs/adr/` (CLAUDE.md rule 7).
8. Stored snapshots, runs, claims and Verdicts stay immutable (rule 10). Schema changes come with an Alembic revision and pass the migration drift test. A change to Schema Archaeologist's tables also raises the local file's version and adds its upgrade (ADR 0026).
9. Docs that the change makes wrong are updated in the same pull request: README, CLAUDE.md commands, `docs/`.
