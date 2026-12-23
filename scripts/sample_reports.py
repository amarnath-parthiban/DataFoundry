"""Sample run reports for a release (ticket 011): clean and dirty Pagila, each analyzed with the
Pagila fold model, so their confidences match the held-out Pagila numbers on the evaluation page.

    uv run python scripts/sample_reports.py reports/v<version>

Needs DATAFOUNDRY_BENCHMARK_DATABASE_URL (a PostgreSQL maintenance database URL). Uses in-memory
app state; writes <out>/pagila-clean/ and <out>/pagila-dirty/, each with run.json and run.html.
"""

import os
import sys
import uuid
from importlib.resources import files
from pathlib import Path

from datafoundry_cli.code_commit import code_commit
from schema_archaeologist import api


def main() -> int:
    out = Path(sys.argv[1])
    server_url = os.environ["DATAFOUNDRY_BENCHMARK_DATABASE_URL"]
    shipped = Path(str(files("schema_archaeologist") / "scoring_models"))
    version = api.load_model()[0].version
    fold, sha256 = api.load_model(shipped / f"sa-model-{version}-without-pagila.json")
    config = api.RunConfig(model=fold, model_sha256=sha256)
    pagila = api.load_benchmark("pagila")
    clean = api.prepare_postgres(pagila, server_url)
    dirty = api.prepare_dirty(pagila, clean, server_url).prepared
    for name, database in (("pagila-clean", clean), ("pagila-dirty", dirty)):
        adapters = api.in_memory()
        source = api.add_source(adapters, name=name, url=database.source.url)
        api.take_snapshot(adapters, source, database.password)
        run = api.analyze(
            adapters,
            source,
            database.password,
            trace_id=uuid.uuid4().hex,
            code_commit=code_commit(),
            config=config,
        )
        report = api.build_report(adapters, run.id)
        api.write_json_report(report, out / name)
        print(api.write_html_report(report, out / name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
