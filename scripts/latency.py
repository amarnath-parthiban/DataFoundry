"""TPC-H at scale factor 1, for latency only (ticket 008): each phase's time, the total and
the peak working set, against row counts, on SQLite and on PostgreSQL.

    uv run python scripts/latency.py reports/v<version>/latency.json [--engine sqlite]
    uv run python scripts/latency.py sf10.json --engine sqlite --scale-factor 10

Each scale factor is generated once: as SQLite into the benchmark cache
(DATAFOUNDRY_BENCHMARK_DIR, about 1 GB per SF), and for PostgreSQL into its own database on
DATAFOUNDRY_BENCHMARK_DATABASE_URL. Neither is committed. The peak is the process's so far, so
run one engine per process to read each engine's own. Ticket 020 bounds SF10 on SQLite at an
8 GB peak and 30 minutes. Runs are scored with the TPC-H fold model, so the accuracy reported
alongside is held out; SF0.01 stays the accuracy benchmark. Run it locally, never in CI.
"""

import argparse
import json
import logging
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from importlib.resources import files
from pathlib import Path

from mirage_latency import peak_memory_mb

from datafoundry_cli.code_commit import code_commit
from schema_archaeologist import api
from schema_archaeologist.evaluation import benchmarks
from schema_archaeologist.evaluation.metrics import (
    key_id,
    relationship_id,
    score_keys,
    score_relationships,
)

SCALE_FACTOR = 1.0  # the default; --scale-factor for larger runs
ENGINES = ("sqlite", "postgresql")


def _tpch(scale_factor: float) -> benchmarks.Benchmark:
    tpch = api.load_benchmark("tpch")
    source = tpch.source
    assert isinstance(source, benchmarks.TpchSource)
    return tpch.model_copy(
        update={"source": source.model_copy(update={"scale_factor": scale_factor})}
    )


def _database(benchmark: benchmarks.Benchmark, engine: str) -> benchmarks.PreparedDatabase:
    if engine == "sqlite":
        return benchmarks.PreparedDatabase.sqlite(benchmark.name, benchmarks.prepare(benchmark))
    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if not server_url:
        raise SystemExit("PostgreSQL needs DATAFOUNDRY_BENCHMARK_DATABASE_URL.")
    return api.prepare_postgres(benchmark, server_url)


def _run(
    benchmark: benchmarks.Benchmark, engine: str, config: api.RunConfig, scale_factor: float
) -> dict[str, object]:
    database = _database(benchmark, engine)
    adapters = api.in_memory()
    source = api.add_source(adapters, name=f"tpch-sf{scale_factor:g}", url=database.source.url)
    started = time.perf_counter()
    api.take_snapshot(adapters, source, database.password)
    snapshot_ms = round((time.perf_counter() - started) * 1000)
    started = time.perf_counter()
    run = api.analyze(adapters, source, database.password, trace_id=uuid.uuid4().hex, config=config)
    analysis_ms = round((time.perf_counter() - started) * 1000)
    if run.status != "completed":
        raise SystemExit(f"The {engine} run failed: {run.error_class}: {run.error_message}")
    claims = api.get_claims(adapters, run.id)
    keys = [key_id(c.asset, c.columns) for c in claims if isinstance(c, api.InferredKey)]
    links = [
        relationship_id(
            c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns
        )
        for c in claims
        if isinstance(c, api.InferredRelationship)
    ]
    truth = benchmark.ground_truth
    rows = run.metadata.row_counts
    return {
        "engine": engine,
        "rows": sum(rows.values()),
        "row_counts": rows,
        "snapshot_ms": snapshot_ms,
        "analysis_ms": analysis_ms,
        "peak_working_set_mb": round(peak_memory_mb()),
        "phases": [p.model_dump() for p in run.metadata.phases],
        "keys": score_keys(keys, truth.keys)[0].model_dump(),
        "relationships": score_relationships(links, truth, benchmark.undeclared_but_valid)[
            0
        ].model_dump(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="the JSON file to write; refused if it exists")
    parser.add_argument("--engine", choices=ENGINES, action="append")
    parser.add_argument("--scale-factor", type=float, default=SCALE_FACTOR)
    parser.add_argument(
        "--model", type=Path, help="the TPC-H fold model; the shipped one if left out"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if args.out.exists():
        raise SystemExit(f"{args.out} exists: latency results are never overwritten.")
    version = package_version("datafoundry-schema-archaeologist")
    shipped = Path(str(files("schema_archaeologist") / "scoring_models"))
    # The shipped model's own version: between releases the package is ahead of it.
    model_version = api.load_model()[0].version
    fold, sha256 = api.load_model(
        args.model or shipped / f"sa-model-{model_version}-without-tpch.json"
    )
    if "tpch" in {t.database for t in fold.trained_on}:
        raise SystemExit(f"{fold.version} was trained on TPC-H: use its fold model.")
    config = api.RunConfig(model=fold, model_sha256=sha256)
    commit = code_commit()
    benchmark = _tpch(args.scale_factor)
    runs = []
    for engine in args.engine or ENGINES:
        print(f"TPC-H SF{args.scale_factor:g} on {engine}...", flush=True)
        runs.append(_run(benchmark, engine, config, args.scale_factor))
        print(
            f"  {runs[-1]['analysis_ms']} ms for {runs[-1]['rows']} rows,"
            f" peak {runs[-1]['peak_working_set_mb']} MB",
            flush=True,
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "algorithm_version": version,
        "code_commit": commit,
        "benchmark": "tpch",
        "scale_factor": args.scale_factor,
        "model": {"version": fold.version, "sha256": sha256},
        "runs": runs,
    }
    args.out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
