"""Data Mirage's round-trip demo (ticket 107).

1. Analyze a benchmark whose declared keys are stripped, so every Relationship is inferred.
2. Generate a synthetic SQLite copy from that AnalysisRun.
3. Strip the copy's declared keys and analyze it the same way.
4. Compare the Relationships the two runs select.

Step 3 strips the copy because `generate` declares its keys: analyzing the copy as written
would hand the Relationships back without looking at the data. Stripped, they come back only
if the synthetic rows still carry them.

    uv run python scripts/demo_mirage.py <out> [benchmark] [--seed N] [--scale S]

`--scale` generates a copy with its entity and fact tables S times the source's rows; lookup
tables keep theirs (issue 57).

The benchmark defaults to pagila, a PostgreSQL dump, which needs
DATAFOUNDRY_BENCHMARK_DATABASE_URL (a maintenance database URL). Chinook and TPC-H run from
SQLite with no server. Both runs use the shipped fold model trained without that benchmark,
so no model has seen its answers. App state is in memory; nothing touches the app database.
Writes into <out> (refused if it exists):

    source/run.json, run.html          the source's AnalysisRun
    synthetic.sqlite, synthetic.json   the copy and its SyntheticDataset record
    synthetic-stripped.sqlite          the copy with its declared keys removed
    dataset/dataset.json, dataset.html the Data Mirage report
    synthetic/run.json, run.html       the stripped copy's AnalysisRun

Prints the comparison and exits 1 when a Relationship is lost or gained.
"""

import argparse
import os
import sys
import uuid
from importlib.resources import files
from pathlib import Path

from data_mirage import api as mirage
from datafoundry_cli.code_commit import code_commit
from schema_archaeologist import api as sa
from schema_archaeologist.evaluation.strip import strip_sqlite

Link = tuple[str, tuple[str, ...], str, tuple[str, ...]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("benchmark", nargs="?", default="pagila")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--scale", type=float, default=1.0)
    args = parser.parse_args()
    out: Path = args.out
    if out.exists():
        print(f"{out} already exists; the demo never overwrites.", file=sys.stderr)
        return 2
    out.mkdir(parents=True)

    shipped = Path(str(files("schema_archaeologist") / "scoring_models"))
    version = sa.load_model()[0].version
    fold, sha256 = sa.load_model(shipped / f"sa-model-{version}-without-{args.benchmark}.json")
    config = sa.RunConfig(model=fold, model_sha256=sha256)
    benchmark = sa.load_benchmark(args.benchmark)
    if benchmark.source.kind == "postgres_dump":
        prepared = sa.prepare_postgres(benchmark, os.environ["DATAFOUNDRY_BENCHMARK_DATABASE_URL"])
        url, password = prepared.source.url, prepared.password
    else:
        url, password = f"sqlite:///{sa.prepare_benchmark(benchmark).as_posix()}", None

    adapters = sa.in_memory()
    trace_id = uuid.uuid4().hex
    run_id, source_links = _analyze(
        adapters, args.benchmark, url, password, config, trace_id, out / "source"
    )

    generation = mirage.generate(
        adapters,
        run_id,
        datasets=mirage.in_memory(),
        password_of=lambda _: password,
        trace_id=trace_id,
        code_commit=code_commit(),
        seed=args.seed,
        out=out / "synthetic.sqlite",
        scale=args.scale,
    )
    mirage.write_json_report(generation.dataset, out / "dataset")
    print(mirage.write_html_report(generation.dataset, out / "dataset"))

    stripped = out / "synthetic-stripped.sqlite"
    strip_sqlite(Path(generation.target), stripped)
    copy_url = f"sqlite:///{stripped.as_posix()}"
    _, copy_links = _analyze(
        adapters, f"{args.benchmark}-synthetic", copy_url, None, config, trace_id, out / "synthetic"
    )

    kept, lost, gained = (
        source_links & copy_links,
        source_links - copy_links,
        copy_links - source_links,
    )
    print(f"\n{args.benchmark}, seed {args.seed}, scale {args.scale:g}:")
    print(f"  {len(source_links)} Relationships inferred from the source")
    print(f"  {len(kept)} inferred again from the stripped synthetic copy")
    for label, links in (("lost", lost), ("gained", gained)):
        for link in sorted(links):
            print(f"  {label}: {_show(link)}")
    return 0 if not lost and not gained else 1


def _analyze(
    adapters: sa.Adapters,
    name: str,
    url: str,
    password: str | None,
    config: sa.RunConfig,
    trace_id: str,
    directory: Path,
) -> tuple[uuid.UUID, set[Link]]:
    """Analyze one source and write its run report. Returns the run's ID and its selected
    Relationships with schemas dropped, since the SQLite copy has none."""
    source = sa.add_source(adapters, name=name, url=url)
    sa.take_snapshot(adapters, source, password)
    run = sa.analyze(
        adapters, source, password, trace_id=trace_id, code_commit=code_commit(), config=config
    )
    report = sa.build_report(adapters, run.id)
    sa.write_json_report(report, directory)
    print(sa.write_html_report(report, directory))
    return run.id, {
        (
            _bare(c.dependent_asset),
            c.dependent_columns,
            _bare(c.referenced_asset),
            c.referenced_columns,
        )
        for c in sa.get_claims(adapters, run.id)
        if c.kind == "relationship"
    }


def _bare(asset: str) -> str:
    return asset.rpartition(".")[2]


def _show(link: Link) -> str:
    child, child_columns, parent, parent_columns = link
    return f"{child}({', '.join(child_columns)}) -> {parent}({', '.join(parent_columns)})"


if __name__ == "__main__":
    sys.exit(main())
