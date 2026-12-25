"""The ideas that were measured and dropped, with their numbers read from committed reports.

Each function raises when its report no longer supports the conclusion the page states, so the
text cannot outlive the evidence (ADR 0023).
"""

import json
from pathlib import Path
from statistics import fmean
from typing import Any

from datafoundry_site.results import ReportError

EMBEDDINGS = "experiments/name-embeddings.json"
RECALIBRATION = "experiments/verdict-recalibration-postgresql.json"
SDV = "mirage/sdv-comparison"
DP = "mirage/dp-experiment-postgres/curves.json"
DP_SMALL = "mirage/dp-experiment/curves.json"

Rows = list[tuple[str, ...]]


def _load(reports: Path, path: str) -> Any:
    return json.loads((reports / path).read_text(encoding="utf-8"))


def _holds(path: str, claim: str, held: bool) -> None:
    if not held:
        raise ReportError(f"{path} no longer shows that {claim}")


def embeddings(reports: Path) -> dict[str, Any]:
    found = _load(reports, EMBEDDINGS)
    without, with_it = found["pooled"]["without"], found["pooled"]["with"]
    _holds(
        EMBEDDINGS,
        "embeddings raise F1 and make log loss worse",
        with_it["relationship_f1"] > without["relationship_f1"]
        and with_it["mean_log_loss"] > without["mean_log_loss"],
    )
    worse = [d for d in found["databases"] if d["with"]["log_loss"] > d["without"]["log_loss"]]
    return {
        "data": EMBEDDINGS,
        "worse": len(worse),
        "databases": len(found["databases"]),
        "rows": [
            (name, f"{arm['relationship_f1']:.3f}", f"{arm['mean_log_loss']:.4f}")
            for name, arm in (("Without embeddings", without), ("With embeddings", with_it))
        ],
    }


def recalibration(reports: Path) -> dict[str, Any]:
    pooled = _load(reports, RECALIBRATION)["results"]["0.25"]["pooled"]

    def mean(arm: str, measure: str) -> float:
        return float(pooled[arm][f"relationship_{measure}"]["mean"])

    arms = {"fold model": "Scores left alone", "shift": "Shifted", "platt": "Shifted and scaled"}
    _holds(
        RECALIBRATION,
        "each recalibration makes log loss worse",
        all(mean(arm, "log_loss") > mean("fold model", "log_loss") for arm in ("shift", "platt")),
    )
    return {
        "data": RECALIBRATION,
        "rows": [
            (name, f"{mean(arm, 'f1'):.3f}", f"{mean(arm, 'log_loss'):.4f}")
            for arm, name in arms.items()
        ],
    }


def sdv(reports: Path) -> dict[str, Any]:
    def passed(database: dict[str, Any]) -> bool:
        return not any(seed["missed"] for seed in database["seeds"])

    rows: Rows = []
    met = []
    for folder, name in (("gaussian_copula", "Our copula"), ("sdv", "SDV's copula")):
        databases = _load(reports, f"{SDV}/{folder}/mirage_evaluation.json")["databases"]
        met.append(sum(passed(d) for d in databases))
        fidelity = [fmean(s["median_column_fidelity"] for s in d["seeds"]) for d in databases]
        seconds = [fmean(s["seconds"] for s in d["seeds"]) for d in databases]
        rows.append(
            (
                name,
                f"{met[-1]} of {len(databases)}",
                f"{min(fidelity):.2f} to {max(fidelity):.2f}",
                f"{sum(seconds):.0f} s",
            )
        )
    _holds(SDV, "SDV's copula passes on fewer databases", met[1] < met[0])
    return {"data": f"{SDV}/comparison.md", "rows": rows}


def privacy(reports: Path) -> dict[str, Any]:
    larger, small = _load(reports, DP)["curves"], _load(reports, DP_SMALL)["curves"]
    private = {
        name: [p for p in points if p["generator"] == "dp"]
        for name, points in (larger | small).items()
    }
    for name in larger:
        passed = any(p["passed"] for p in private[name])
        _holds(DP, f"no epsilon passes on {name}", not passed)
    return {
        "data": DP,
        "small": DP_SMALL,
        "none": len(larger),
        "databases": len(private),
        "rows": [
            (
                name,
                f"{points[0]['epsilon']:g} to {points[-1]['epsilon']:g}",
                f"{sum(p['passed'] for p in points)} of {len(points)}",
            )
            for name, points in private.items()
        ],
    }
