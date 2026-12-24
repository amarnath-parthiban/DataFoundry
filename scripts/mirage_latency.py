"""TPC-H at a larger scale factor through Data Mirage (issue 65): each phase's time, the peak
memory and the integrity result of one seed, against the stated memory limit.

    uv run python scripts/mirage_latency.py reports/mirage/latency/tpch-sf1.json --scale-factor 1

The SQLite copy is generated once into the benchmark cache (DATAFOUNDRY_BENCHMARK_DIR, about
1 GB at SF1) and never committed. Run one scale factor per process, so the peak is that run's.
Run it locally, never in CI. Exits 1 when the run breaks integrity or passes the limit.
"""

import argparse
import ctypes
import json
import sqlite3
import sys
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from data_mirage import api as mirage
from data_mirage.application.generation import data_mirage_version
from data_mirage.evaluation import harness
from schema_archaeologist import api as sa
from schema_archaeologist.evaluation import benchmarks

MEMORY_LIMIT_MB = 9216  # TPC-H SF1, one seed (issue 65): 8.3 GB measured, with headroom


def peak_memory_mb() -> float:
    """The process's peak resident memory so far."""
    if sys.platform == "win32":
        from ctypes import wintypes

        class Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                *(
                    (name, ctypes.c_size_t)
                    for name in (
                        "PeakWorkingSetSize",
                        "WorkingSetSize",
                        "QuotaPeakPagedPoolUsage",
                        "QuotaPagedPoolUsage",
                        "QuotaPeakNonPagedPoolUsage",
                        "QuotaNonPagedPoolUsage",
                        "PagefileUsage",
                        "PeakPagefileUsage",
                    )
                ),
            ]

        counters = Counters(cb=ctypes.sizeof(Counters))
        kernel32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        if not psapi.GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            raise OSError("GetProcessMemoryInfo failed")
        return int(counters.PeakWorkingSetSize) / 2**20
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 2**20 if sys.platform == "darwin" else peak / 2**10  # bytes, or KiB on Linux


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="the JSON file to write; refused if it exists")
    parser.add_argument("--scale-factor", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--no-baseline", action="store_true", help="as generate --no-baseline")
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit(f"{args.out} exists: latency results are never overwritten.")
    tpch = sa.load_benchmark("tpch")
    assert isinstance(tpch.source, benchmarks.TpchSource)
    benchmark = tpch.model_copy(
        update={"source": tpch.source.model_copy(update={"scale_factor": args.scale_factor})}
    )
    path = sa.prepare_benchmark(benchmark)
    source = sa.add_source(sa.in_memory(), name="tpch", url=f"sqlite:///{path.as_posix()}")
    truth = benchmark.ground_truth
    keys, relationships = harness._ground_truth(
        [(k.asset, k.columns) for k in truth.keys],
        [(r.from_asset, r.from_columns, r.to_asset, r.to_columns) for r in truth.relationships],
    )
    print(f"TPC-H SF{args.scale_factor:g}, seed {args.seed}...", flush=True)
    result = harness.evaluate_source(
        f"tpch-sf{args.scale_factor:g}",
        source,
        None,
        keys,
        relationships,
        seeds=[args.seed],
        trace_id=uuid.uuid4().hex,
        bar=mirage.PassBar(),
        source_sha256=benchmarks.sha256_of(path),
        engine="sqlite",
        with_baseline=not args.no_baseline,
    )
    peak = round(peak_memory_mb())
    with closing(sqlite3.connect(path)) as connection:
        names = [
            n for (n,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        ]
        rows = sum(connection.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names)  # noqa: S608 - the file's own names
    (run,) = result.seeds
    document = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "data_mirage_version": data_mirage_version(),
        "benchmark": "tpch",
        "scale_factor": args.scale_factor,
        "platform": sys.platform,
        "baseline": not args.no_baseline,
        "rows": rows,
        "memory_limit_mb": MEMORY_LIMIT_MB,
        "peak_memory_mb": peak,
        "result": result.model_dump(mode="json"),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{rows} rows in {run.seconds:.0f} s, peak {peak} MB; phases {run.phase_ms}")
    print(f"integrity violations {run.integrity_violations}; error {run.error_class}")
    print(args.out)
    return 0 if run.integrity_violations == 0 and peak <= MEMORY_LIMIT_MB else 1


if __name__ == "__main__":
    sys.exit(main())
