"""The worked examples, read from committed report files and placed for drawing.

Each function reads one real artifact and returns what a template draws. Positions are chosen by
hand and are the only thing here that does not come from the file: a table or node without a
position raises, so an example cannot silently lose a part of its report.
"""

import base64
import json
from pathlib import Path
from typing import Any

Json = dict[str, Any]
WALKTHROUGH = "platform/2026-12-24/walkthrough.json"
SCHEMA_RUN = "v0.2.0/pagila-clean/run.json"
SCHEMA_SCORE = "v0.2.0/evaluation.json"
DATASET = "mirage/v0.1.0/pagila/dataset/dataset.json"
PLAN = "intent/v0.2.0/demo/plan/plan.json"
PLAN_RUN = "intent/v0.2.0/demo/report/plan_run.json"
CONTRACT_RUN = "contract/v0.1.0/demo/contract_run.json"
INVESTIGATION = "autopsy/v0.1.0/demo/investigation.json"


def _load(reports: Path, path: str) -> Any:
    return json.loads((reports / path).read_text(encoding="utf-8"))


# ---- Schema Archaeologist: the Relationships of Pagila -------------------------------------------

_BOX = (124, 34)
_PAGILA = {  # column and row on the drawing
    "payment": (0, 3.7),
    "rental": (1, 2.6),
    "film_actor": (2, 0),
    "film_category": (2, 1),
    "inventory": (2, 2.1),
    "staff": (2, 3.2),
    "customer": (2, 4.4),
    "actor": (3, 0),
    "category": (3, 1),
    "film": (3, 2.1),
    "store": (3, 3.2),
    "address": (3, 4.4),
    "language": (4, 2.1),
    "city": (4, 4.4),
    "country": (5, 4.4),
}
_FEATURES = {
    "containment": "Values found in the referenced Key",
    "name_similarity": "Column names are alike",
    "names_referenced_table": "Column name spells the table",
    "key_coverage": "Referenced rows are covered",
    "range_fit": "Value range fits",
    "length_difference": "Value lengths differ",
    "table_size_ratio": "Table size ratio",
    "dependent_uniqueness": "Values rarely repeat",
    "exact_type_match": "Column types are the same",
    "dependent_is_key": "Column is a Key itself",
    "self_reference": "Table refers to itself",
    "most_specific": "Best fitting table for the name",
}


def schema_graph(reports: Path) -> Json:
    """Every Relationship proposed for Pagila with its Evidence, and the declared ones missed."""
    claims = [c for c in _load(reports, SCHEMA_RUN)["claims"] if c["kind"] == "relationship"]
    score = next(d for d in _load(reports, SCHEMA_SCORE)["databases"] if d["database"] == "pagila")
    links = []
    for claim in claims:
        child, parent = _table(claim["dependent_asset"]), _table(claim["referenced_asset"])
        pushes = sorted(claim["evidence"]["contributions"].items(), key=lambda p: -abs(p[1]))[:6]
        largest = max(abs(push) for _, push in pushes)
        links.append(
            {
                "id": f"{child}-{'-'.join(claim['dependent_columns'])}",
                "child": child,
                "column": ", ".join(claim["dependent_columns"]),
                "parent": parent,
                "parent_column": ", ".join(claim["referenced_columns"]),
                "confidence": claim["confidence"],
                "path": _pagila_path(child, parent),
                "pushes": [
                    {
                        "label": _FEATURES[name],
                        "push": push,
                        "value": claim["evidence"]["features"][name],
                        "width": round(100 * abs(push) / largest),
                    }
                    for name, push in pushes
                ],
                "rival": _rival(claim["evidence"]["rivals"]),
            }
        )
    missed = []
    for miss in score["misses"]:
        if miss["claim"] == "relationship" and miss["error"] == "false negative":
            child, parent = (_table(side) for side in miss["subject"].split(" -> "))
            missed.append({"subject": miss["subject"], "path": _pagila_path(child, parent)})
    used = {name for link in links for name in (link["child"], link["parent"])}
    if used - set(_PAGILA):
        raise ValueError(f"no position for the tables {sorted(used - set(_PAGILA))}")
    return {
        "tables": [
            {"name": name, "x": x, "y": y, "w": _BOX[0], "h": _BOX[1]}
            for name, (x, y) in ((name, _pagila_corner(name)) for name in _PAGILA)
        ],
        "links": sorted(links, key=lambda link: link["confidence"]),
        "missed": missed,
        "neutral": score["relationships"]["neutral"],
        "correct": score["relationships"]["true_positives"],
    }


def _table(subject: str) -> str:
    return subject.split(" (")[0].removeprefix("public.")


def _pagila_corner(name: str) -> tuple[float, float]:
    column, row = _PAGILA[name]
    return 10 + column * 172, 12 + row * 66


def _pagila_path(child: str, parent: str) -> str:
    (x1, y1), (x2, y2) = _pagila_corner(child), _pagila_corner(parent)
    y1, y2 = y1 + _BOX[1] / 2, y2 + _BOX[1] / 2
    if x1 == x2:  # the same column: leave and enter on the right
        x1, x2 = x1 + _BOX[0], x2 + _BOX[0]
        return f"M{x1:g} {y1:g}C{x1 + 34:g} {y1:g} {x2 + 34:g} {y2:g} {x2:g} {y2:g}"
    x1 += _BOX[0]
    bend = (x2 - x1) / 2
    return f"M{x1:g} {y1:g}C{x1 + bend:g} {y1:g} {x2 - bend:g} {y2:g} {x2:g} {y2:g}"


def _rival(rivals: list[Json]) -> Json | None:
    if not rivals:
        return None
    best = max(rivals, key=lambda rival: rival["confidence"])
    return {
        "subject": best["subject"].split(" -> ")[1].removeprefix("public."),
        "confidence": best["confidence"],
        "lost_on": _FEATURES[best["lost_on"]],
    }


# ---- Data Mirage: source beside synthetic --------------------------------------------------------

_SHOWN = (
    ("public.payment", "amount"),
    ("public.film", "length"),
    ("public.film", "rating"),
    ("public.rental", "rental_date"),
    ("public.film", "rental_rate"),
)


def distributions(reports: Path) -> Json:
    """Source and synthetic shares for a few Pagila columns, from the dataset's own report."""
    dataset = _load(reports, DATASET)
    charts = {
        (chart["table"], chart["column"]): chart
        for chart in dataset["charts"]["histograms"] + dataset["charts"]["categories"]
    }
    scores = {(c["table"], c["column"]): c["score"] for c in dataset["fidelity"]["columns"]}
    columns = []
    for key in _SHOWN:
        chart = charts[key]
        labels = chart.get("labels") or [
            f"{low} to {high}"
            for low, high in zip(chart["edges"], chart["edges"][1:], strict=False)
        ]
        top = max(*chart["source"], *chart["synthetic"])
        columns.append(
            {
                "name": f"{_table(key[0])}.{key[1]}",
                "score": scores[key],
                "first": labels[0].split(" to ")[0][:10],
                "last": labels[-1].split(" to ")[-1][:10],
                "bins": [
                    {
                        "label": label,
                        "source": source,
                        "synthetic": synthetic,
                        "source_height": round(100 * source / top, 1),
                        "synthetic_height": round(100 * synthetic / top, 1),
                    }
                    for label, source, synthetic in zip(
                        labels, chart["source"], chart["synthetic"], strict=True
                    )
                ],
            }
        )
    return {
        "columns": columns,
        "tables": len(dataset["tables"]),
        "checks": len(dataset["checks"]),
        "violations": sum(check["violations"] for check in dataset["checks"]),
        "seed": dataset["config"]["seed"],
    }


# ---- Intent Compiler: a Plan, Step by Step -------------------------------------------------------


def plan_steps(reports: Path) -> Json:
    """The release demo's Plan: each typed Step, the SQL it became and the rows it gave."""
    plan = _load(reports, PLAN)["attempt"]["plan"]
    report = _load(reports, PLAN_RUN)
    finished = {
        event["payload"]["step"]: event["payload"]
        for event in report["events"]
        if event["name"] == "plan_run.step_finished"
    }
    steps = []
    for written, compiled in zip(plan["intent"]["steps"], plan["steps"], strict=True):
        if written["name"] != compiled["name"]:
            raise ValueError(f"Plan Steps are out of order at {compiled['name']}")
        steps.append(
            {
                "name": compiled["name"],
                "op": compiled["op"],
                "typed": _typed(written),
                "sql": compiled["sql"],
                "rows": finished[compiled["name"]].get("rows"),
            }
        )
    return {
        "source": plan["source"],
        "hash": plan["intent_hash"],
        "steps": steps,
        "outcome": report["run"]["outcome"],
        "result_rows": report["run"]["result_rows"],
        "result_sha256": report["run"]["result_sha256"],
        "result_columns": report["run"]["result_columns"],
    }


def _typed(step: Json) -> str:
    """A Step as the lines a person writes, without the defaults left out of the file."""
    shown = {key: value for key, value in step.items() if value not in (None, [], False)}
    return "\n".join(f"{key}: {_yaml(value)}" for key, value in shown.items())


def _yaml(value: Any) -> str:
    if isinstance(value, dict):
        inner = ", ".join(
            f"{key}: {_yaml(item)}" for key, item in value.items() if item not in (None, False)
        )
        return "{" + inner + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_yaml(item) for item in value) + "]"
    return str(value)


def request_outcomes(reports: Path, path: str) -> list[Json]:
    """Every Request of one evaluation: what the module did, and what plain SQL did."""
    outcomes = []
    for result in _load(reports, path)["results"]:
        refuse = result["expect"] != "compile"
        baseline = (result.get("baseline") or {}).get("execution")
        outcomes.append(
            {
                "id": result["id"],
                "refuse": refuse,
                "met": result["miss"] is None,
                "miss": (result["miss"] or "").replace("_", " "),
                "baseline": None if refuse else baseline == "matched",
            }
        )
    return outcomes


# ---- ContractBreaker: one counterexample ---------------------------------------------------------


def counterexample(reports: Path) -> Json:
    """The release demo's Violation: the bytes sent, the answer and its replays."""
    run = _load(reports, CONTRACT_RUN)["run"]
    first = run["violations"][0]
    request = first["reproduction"][-1]
    body = base64.b64decode(request["body"]).decode("utf-8")
    return {
        "requests": run["requests"],
        "seconds": run["elapsed_s"],
        "seed": run["settings"]["seed"],
        "operation": f"{first['method']} {first['path']}",
        "body": json.dumps(json.loads(body), indent=2),
        "title_length": len(json.loads(body)["title"]),
        "status": first["response"]["status_code"],
        "documented": run["violations"][1]["message"].split("Documented: ")[1],
        "replays_failed": first["replays_failed"],
        "checks": [violation["check"] for violation in run["violations"]],
    }


def detection(reports: Path, path: str) -> list[Json]:
    """Each injected defect of one evaluation, and how many seeds each tool found it in."""
    document = _load(reports, path)
    rows = []
    for defect in document["defects"]:
        found: dict[str, list[bool]] = {"contractbreaker": [], "baseline": []}
        for case in document["cases"]:
            if case["case"]["defect"] == defect["id"]:
                found[case["case"]["tool"]].append(case["detected"])
        rows.append(
            {
                "text": defect["injection"].replace("`", ""),
                "kind": defect["class"].replace("_", " "),
                "known_miss": defect["split"] == "known_miss",
                "ours": found["contractbreaker"],
                "baseline": found["baseline"],
            }
        )
    return rows


# ---- Pipeline Autopsy: a ranked lineage graph ----------------------------------------------------

_LINEAGE = {
    "dataset:file://landing/invoices": (0, 0),
    "dataset:file://landing/invoice_lines": (0, 1),
    "dataset:file://landing/tracks": (0, 2),
    "dataset:file://landing/customers": (0, 3),
    "job:ingest_invoices": (1, 0),
    "job:ingest_invoice_lines": (1, 1),
    "job:ingest_tracks": (1, 2),
    "job:ingest_customers": (1, 3),
    "dataset:duckdb://autopsy/staging.invoices": (2, 0),
    "dataset:duckdb://autopsy/staging.invoice_lines": (2, 1),
    "dataset:duckdb://autopsy/staging.tracks": (2, 2),
    "dataset:duckdb://autopsy/staging.customers": (2, 3),
    "job:join_sales": (3, 1),
    "dataset:duckdb://autopsy/warehouse.sales": (4, 1),
    "job:build_revenue_report": (5, 2),
    "dataset:duckdb://autopsy/reporting.revenue_by_country": (6, 2),
}
_NODE = (142, 44)


def lineage(reports: Path) -> Json:
    """The release demo's Investigation: its graph, both scores of each node and the Evidence."""
    document = _load(reports, INVESTIGATION)
    nodes = {node["id"]: node for node in document["nodes"]}
    if set(nodes) != set(_LINEAGE):
        raise ValueError(f"no position for {sorted(set(nodes) ^ set(_LINEAGE))}")
    drawn = []
    for name, (column, row) in _LINEAGE.items():
        suspect = nodes[name]["suspect"]
        drawn.append(
            {
                "name": name.split("/")[-1].removeprefix("job:"),
                "job": name.startswith("job:"),
                "x": 8 + column * 166,
                "y": 10 + row * 78,
                "w": _NODE[0],
                "h": _NODE[1],
                "score": suspect["score"] if suspect else None,
                "raw": suspect["raw_score"] if suspect else None,
            }
        )
    investigation = document["investigation"]
    return {
        "nodes": drawn,
        "edges": [_lineage_path(start, end) for start, end in document["edges"]],
        "suspects": [_suspect(s) for s in investigation["suspects"] if s["score"] > 0],
        "healthy_runs": len(investigation["healthy_run_ids"]),
        "discount": investigation["config"]["discount"],
        "state": document["workflow_run"]["state"],
    }


def _lineage_path(start: str, end: str) -> str:
    (c1, r1), (c2, r2) = _LINEAGE[start], _LINEAGE[end]
    x1, x2 = 8 + c1 * 166 + _NODE[0], 8 + c2 * 166
    y1, y2 = (10 + row * 78 + _NODE[1] / 2 for row in (r1, r2))
    bend = min((x2 - x1) / 2, 60)
    return f"M{x1:g} {y1:g}C{x1 + bend:g} {y1:g} {x2 - bend:g} {y2:g} {x2:g} {y2:g}"


def _suspect(suspect: Json) -> Json:
    observations = sorted(suspect["evidence"]["observations"], key=lambda o: -o["score"])
    return {
        "rank": suspect["rank"],
        "name": suspect["node"].split(":")[-1],
        "kind": (suspect["failure_class"] or "no class").replace("_", " "),
        "score": suspect["score"],
        "raw": suspect["raw_score"],
        "explained_by": [name.removeprefix("job:") for name in suspect["evidence"]["explained_by"]],
        "observations": [
            {
                "metric": observation["metric"],
                "subject": observation["subject"].split("/")[-1].removeprefix("job:"),
                "observed": _figure(observation["observed"]),
                "healthy": _figure(observation["healthy_median"]),
                "score": observation["score"],
            }
            for observation in observations[:4]
        ],
    }


def _figure(value: float) -> str:
    return f"{value:,.0f}" if value == int(value) else f"{value:.3f}"


# ---- The platform walkthrough --------------------------------------------------------------------


def walkthrough(reports: Path) -> Json:
    """What `scripts/demo_platform.py` wrote, checked for what the page says about it."""
    record: Json = _load(reports, WALKTHROUGH)
    runs, suspects = record["runs"], record["investigation"]["suspects"]
    holds = {
        "every Relationship survived the copy": not record["recovered"]["lost"]
        and not record["recovered"]["gained"],
        "the copy has no integrity violation": record["copy"]["integrity_violations"] == 0,
        "the Verdict cleared the warning": record["intent"]["warnings_before_verdict"]
        and not record["intent"]["warnings"],
        "only the last run failed": [run["succeeded"] for run in runs]
        == [True] * (len(runs) - 1) + [False],
        "the failed Step ranks first": suspects[0]["node"] == f"job:{runs[-1]['failed_step']}",
    }
    if failed := [claim for claim, held in holds.items() if not held]:
        raise ValueError(f"{WALKTHROUGH} no longer shows that {'; '.join(failed)}")
    before = {link["from"]: link["confidence"] for link in record["source"]["relationships"]}
    after = {link["from"]: link["confidence"] for link in record["recovered"]["relationships"]}
    record["links"] = [
        {
            "from": link["from"].removeprefix("main."),
            "to": link["to"].removeprefix("main."),
            "before": before[link["from"]],
            "after": after[link["from"]],
        }
        for link in record["source"]["relationships"]
    ]
    record["healthy_runs"] = sum(run["succeeded"] for run in runs)
    return record
