"""Record real OpenLineage events from a local Airflow, with faults put in by hand (S4.1).

Run it in WSL2 or Linux with the Python of an environment that has `apache-airflow` and
`apache-airflow-providers-openlineage` (see docs/EVALUATION_STRATEGY.md); it is not a dependency
of this project. It writes landing files, starts Airflow on 127.0.0.1, triggers every run, and
writes `events.jsonl` (as Airflow wrote it, but for this computer's home folder and user name)
and `truth.json` to the output folder.

    python record.py <out> [--only run-01]

`PLAN` is the ground truth. It is fixed before any run and says which file or path was damaged,
the node to blame and its failure class, by the simulator's convention: the Job that reads a bad
file, or the source dataset for a schema change. The DAG and its run ids give no hint of it.
"""

import argparse
import csv
import getpass
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any

SHOP = Path("/tmp/shop")  # noqa: S108 - neutral: paths end up in the recorded events
WORK = Path("/tmp/airflow-recording")  # noqa: S108
PORT = 18080
DAG_ID = "daily_sales"

Row = dict[str, Any]
Fault = tuple[str, str, str, str]  # (failure class, magnitude, node, what was done)

INGEST_ORDERS = f"job:{DAG_ID}.ingest_orders"
INGEST_CUSTOMERS = f"job:{DAG_ID}.ingest_customers"
LANDED_CUSTOMERS = f"dataset:file/{SHOP}/landing/customers"  # namespace "file", then the path
FAULTS: tuple[Fault, ...] = (
    ("late_input", "mild", INGEST_ORDERS, "orders.csv lands 10 minutes late"),
    ("late_input", "severe", INGEST_ORDERS, "orders.csv lands 30 minutes late"),
    ("row_count_drop", "mild", INGEST_ORDERS, "25% of the orders are missing"),
    ("row_count_drop", "severe", INGEST_ORDERS, "75% of the orders are missing"),
    (
        "schema_change",
        "mild",
        LANDED_CUSTOMERS,
        "column country renamed to country_code",
    ),
    ("schema_change", "severe", LANDED_CUSTOMERS, "country dropped"),
    ("broken_references", "mild", INGEST_ORDERS, "25% of the orders name no known customer"),
    ("broken_references", "severe", INGEST_ORDERS, "75% of the orders name no known customer"),
    ("null_shift", "mild", INGEST_CUSTOMERS, "25% of the countries are empty"),
    ("null_shift", "severe", INGEST_CUSTOMERS, "75% of the countries are empty"),
    (
        "job_error",
        "mild",
        f"job:{DAG_ID}.build_revenue_report",
        "a file stands where the report's folder goes, so the last Job fails",
    ),
    ("job_error", "severe", INGEST_CUSTOMERS, "a customer_id is not a number, so the Job fails"),
)
HEALTHY, CONTROLS = 7, 5  # as in the simulated benchmark
PLAN: dict[str, tuple[str, Fault | None]] = {
    f"run-{number:02d}": case
    for number, case in enumerate(
        [("healthy", None)] * HEALTHY
        + [("control", None)] * CONTROLS
        + [("fault", f) for f in FAULTS],
        start=1,
    )
}


def _write(path: Path, rows: Sequence[Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")  # renamed when whole, so the sensor never sees half a file
    with part.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    part.rename(path)


def _land(run_id: str, fault: Fault | None) -> float:
    """Write one run's landing files, damaged as the plan says. Returns how many seconds late
    the orders are to land."""
    rng = random.Random(run_id)  # noqa: S311 - made-up rows, not security
    kind, share, late = None, 0.0, 0.0
    if fault is not None:
        kind, share = fault[0], {"mild": 0.25, "severe": 0.75}[fault[1]]
    customers: list[Row] = [
        {"customer_id": i, "country": rng.choice(["Brazil", "Canada", "France", "India"])}
        for i in range(1, 201)
    ]
    products: list[Row] = [
        {"product_id": i, "price": round(rng.uniform(1, 50), 2)} for i in range(1, 51)
    ]
    orders: list[Row] = [
        {
            "order_id": i,
            "customer_id": rng.randint(1, 200),
            "product_id": rng.randint(1, 50),
            "quantity": rng.randint(1, 5),
        }
        for i in range(1, round(2000 * rng.uniform(0.9, 1.1)) + 1)
    ]
    if kind == "late_input":
        late = 600.0 if share < 0.5 else 1800.0
    elif kind == "row_count_drop":
        orders = [row for row in orders if rng.random() >= share]
    elif kind == "schema_change":
        for row in customers:
            country = row.pop("country")
            if share < 0.5:
                row["country_code"] = country
    elif kind == "broken_references":
        for row in orders:
            if rng.random() < share:
                row["customer_id"] += 10_000
    elif kind == "null_shift":
        for row in customers:
            if rng.random() < share:
                row["country"] = ""
    elif kind == "job_error" and share < 0.5:
        (SHOP / run_id).mkdir(parents=True, exist_ok=True)
        (SHOP / run_id / "reports").write_text("not a folder\n", encoding="utf-8")
    elif kind == "job_error":
        customers[100]["customer_id"] = "n/a"
    landing = SHOP / run_id / "landing"
    _write(landing / "customers.csv", customers)
    _write(landing / "products.csv", products)
    if late:
        _write(landing / "orders.waiting", orders)
    else:
        _write(landing / "orders.csv", orders)
    return late


def _environment(events: Path) -> dict[str, str]:
    home = WORK / "home"
    (home / "dags").mkdir(parents=True)
    shutil.copy(Path(__file__).with_name("shop_dag.py"), home / "dags")
    base = f"http://127.0.0.1:{PORT}"
    transport = {"type": "file", "log_file_path": str(events), "append": True}
    return {
        **{key: value for key, value in os.environ.items() if not key.startswith("AIRFLOW")},
        "AIRFLOW_HOME": str(home),
        # `standalone` starts its parts as `airflow`.
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
        "AIRFLOW_CONN_FS_DEFAULT": "fs://",  # the FileSensor's
        "AIRFLOW__CORE__LOAD_EXAMPLES": "false",
        "AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION": "false",
        "AIRFLOW__CORE__EXECUTION_API_SERVER_URL": f"{base}/execution/",
        "AIRFLOW__CORE__HOSTNAME_CALLABLE": "platform.system",  # not this computer's name
        "AIRFLOW__API__HOST": "127.0.0.1",
        "AIRFLOW__API__PORT": str(PORT),
        "AIRFLOW__API__BASE_URL": base,
        "AIRFLOW__OPENLINEAGE__NAMESPACE": "airflow",
        "AIRFLOW__OPENLINEAGE__TRANSPORT": json.dumps(transport),
        "AIRFLOW__USAGE_DATA_COLLECTION__ENABLED": "false",
        "SCARF_ANALYTICS": "false",
    }


def _airflow(env: dict[str, str], *args: str) -> str:
    command = [sys.executable, "-m", "airflow", *args]
    return subprocess.run(command, env=env, check=True, capture_output=True, text=True).stdout  # noqa: S603


def _states(env: dict[str, str]) -> dict[str, str]:
    out = _airflow(env, "dags", "list-runs", DAG_ID, "-o", "json")
    return {run["run_id"]: run["state"] for run in json.loads(out[out.index("[") :])}


def _wait(what: str, ready: Any, *, seconds: float, every: float) -> None:
    deadline = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > deadline:
            raise TimeoutError(f"Waited {seconds:.0f} s for {what}.")
        time.sleep(every)


def _healthy_server() -> bool:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{PORT}/api/v2/monitor/health", timeout=5
        ) as response:
            health = json.load(response)
    except OSError:
        return False
    return all(health[part]["status"] == "healthy" for part in ("metadatabase", "scheduler"))


def _trigger(env: dict[str, str], run_id: str) -> None:
    late = _land(run_id, PLAN[run_id][1])
    _airflow(env, "dags", "trigger", DAG_ID, "--run-id", run_id)
    if late:
        landing = SHOP / run_id / "landing"
        timer = threading.Timer(
            late, lambda: (landing / "orders.waiting").rename(landing / "orders.csv")
        )
        timer.daemon = True
        timer.start()


def _openlineage_ids(events: Path) -> dict[str, str]:
    """Each Airflow run id with the runId of the DAG run's own events."""
    found = {}
    for line in events.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event["job"]["name"] == DAG_ID:
            dag_run = event["run"]["facets"].get("airflowDagRun", {}).get("dagRun", {})
            if "run_id" in dag_run:
                found[dag_run["run_id"]] = event["run"]["runId"]
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--only", nargs="*", choices=PLAN, help="These runs, to try it out.")
    args = parser.parse_args()
    wanted = args.only or list(PLAN)
    args.out.mkdir(parents=True)  # never overwrite a recording
    for folder in (SHOP, WORK):
        folder.mkdir()  # a leftover of an earlier recording is for a person to look at
    events = WORK / "events.jsonl"
    env = _environment(events)
    with (WORK / "airflow.log").open("w") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "airflow", "standalone"],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            _wait("Airflow", _healthy_server, seconds=120, every=3)
            _wait(
                "the DAG",
                lambda: DAG_ID in _airflow(env, "dags", "list", "-o", "plain"),
                seconds=60,
                every=5,
            )
            for run_id in wanted:
                _trigger(env, run_id)
                print("triggered", run_id, flush=True)
            _wait(
                "the runs",
                lambda: {_states(env).get(run) for run in wanted} <= {"success", "failed"},
                seconds=3600,
                every=15,
            )
            time.sleep(15)  # the scheduler emits a DAG run's last event after it ends
            states = _states(env)
            versions = _airflow(env, "version").split()[-1]
        finally:
            server.terminate()  # it stops the scheduler, the API server and the rest
            server.wait(60)
    ids = _openlineage_ids(events)
    truth = {
        "schema_version": 1,
        "evidence": "recorded",
        "airflow": versions,
        "dag": DAG_ID,
        "runs": [
            {
                "run": run_id,
                "openlineage_run_id": ids.get(run_id),
                "role": role,
                "airflow_state": states[run_id],
                "fault": None
                if fault is None
                else dict(zip(("failure_class", "magnitude", "node", "done"), fault, strict=True)),
            }
            for run_id, (role, fault) in PLAN.items()
            if run_id in wanted
        ],
    }
    recorded = events.read_text(encoding="utf-8")
    # Tracebacks hold the environment's path, and the DAG run who triggered it.
    recorded = recorded.replace(str(Path.home()), "/home/airflow")
    recorded = recorded.replace(f'"{getpass.getuser()}"', '"airflow"')
    (args.out / "events.jsonl").write_text(recorded, encoding="utf-8")
    (args.out / "truth.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
