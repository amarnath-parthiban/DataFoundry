# DataFoundry

A local-first data engineering platform. Its flagship module, **Schema Archaeologist**, takes an undocumented database and infers its keys and relationships from the data itself. Every inference comes with a calibrated confidence and the evidence behind it, and the method is measured against benchmark databases with known ground truth.

It runs entirely on your machine, at no cost. Inference is statistical and needs no LLM.

## Status

Early Phase 1. The repository skeleton, tooling and CI are in place; Schema Archaeologist's inference is not built yet. The planning decisions behind the design are in [`.wayfinder/`](.wayfinder/000-map.md) and [`docs/adr/`](docs/adr/).

Planned modules, in order: Schema Archaeologist, then Data Mirage (synthetic relational data with fidelity and privacy auditing), then Pipeline Autopsy (root-cause ranking for pipeline failures) as a stretch goal.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Docker. On Windows, run Docker Engine inside WSL2.

```sh
git clone https://github.com/amarnath-parthiban/DataFoundry.git
cd DataFoundry
uv sync
uv run datafoundry --version
```

To run the full test suite, start PostgreSQL first:

1. Copy `.env.example` to `.env` and set both passwords.
2. Run `docker compose up -d`. On Windows, run it inside WSL2 and keep a WSL terminal open; WSL stops the VM, and PostgreSQL with it, when no session is left.
3. Point the tests at the server, then run them:

   ```sh
   export DATAFOUNDRY_TEST_DATABASE_URL=postgresql+psycopg://datafoundry:<password>@127.0.0.1:5432/postgres
   uv run pytest
   ```

Use `127.0.0.1` rather than `localhost`: on Windows, `localhost` tries IPv6 first and stalls.

## Development

The commands for linting, type checking, boundary contracts and tests are listed in [CLAUDE.md](CLAUDE.md#commands). Every change meets the [definition of done](docs/DEFINITION_OF_DONE.md).

## License

[MIT](LICENSE).
