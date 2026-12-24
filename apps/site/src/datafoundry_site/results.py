"""Reads one evaluation's results out of the report file it wrote.

Each report format has one reader. A reader takes values from the file and formats them; it never
supplies one. A file that lacks a value, or contradicts what the catalogue says about it, stops the
build.
"""

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from datafoundry_site.catalog import Evaluation
from report_kit.decisions import RateDecision, decide

Json = dict[str, Any]


@dataclass(frozen=True)
class Check:
    """One line of a pass bar."""

    key: str  # the same check in two evaluations has the same key
    text: str  # with its bar, in words
    measured: str
    passed: bool
    rate: RateDecision | None = None  # for a check on a share of cases


@dataclass(frozen=True)
class Metric:
    name: str
    text: str
    meaning: str


@dataclass(frozen=True)
class Comparison:
    """The module's score beside the simpler answers scored on the same cases."""

    measure: str
    ours: float
    baselines: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class Cell:
    text: str
    share: float | None = None  # drawn as a bar, 0 to 1
    missed: bool = False


@dataclass(frozen=True)
class Breakdown:
    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Cell, ...], ...]


@dataclass(frozen=True)
class Result:
    evaluation: Evaluation
    started: datetime
    checks: tuple[Check, ...]
    metrics: tuple[Metric, ...]
    comparison: Comparison | None
    breakdown: Breakdown | None
    facts: tuple[tuple[str, str], ...] = field(default=())

    @property
    def met(self) -> int:
        return sum(check.passed for check in self.checks)

    @property
    def misses(self) -> tuple[Check, ...]:
        return tuple(check for check in self.checks if not check.passed)


class ReportError(ValueError):
    """A report file does not hold what the catalogue says it holds."""


def read(reports: Path, evaluation: Evaluation, version: str | None = None) -> Result:
    """`evaluation`'s results. `version` is the release's, checked where the report states one."""
    path = reports / evaluation.report.data
    document = json.loads(path.read_text(encoding="utf-8"))
    try:
        result = _READERS[evaluation.report.format](document, evaluation)
        _agree(document, evaluation, version)
    except (KeyError, IndexError, TypeError, ZeroDivisionError) as error:
        raise ReportError(f"{evaluation.report.data}: {type(error).__name__} {error}") from error
    except ReportError as error:
        raise ReportError(f"{evaluation.report.data}: {error}") from error
    return result


def _agree(document: Json, evaluation: Evaluation, version: str | None) -> None:
    """The report's own split, evidence and version, where it states them."""
    split = document.get("split", document.get("case_set"))
    if "holdout" in document:
        split = "holdout" if document["holdout"] else "development"
    if split not in (None, evaluation.split):
        raise ReportError(f"it is a {split} report, not {evaluation.split}")
    if document.get("evidence", evaluation.evidence) != evaluation.evidence:
        raise ReportError(f"its evidence is {document['evidence']}, not {evaluation.evidence}")
    stated = document.get("algorithm_version") if "databases" in document else None
    stated = document.get("data_mirage_version", stated)
    if version is not None and stated not in (None, version):
        raise ReportError(f"version {stated} wrote it, not {version}")


def _expect(passed: bool, checks: Iterable[Check]) -> None:
    if passed != all(check.passed for check in checks):
        raise ReportError("its own verdict contradicts its checks")


def two(value: float, bar: float | None = None) -> str:
    """Two decimals, or three where two would round a miss onto its bar, as 0.849 against 0.85."""
    text = f"{value:.2f}"
    crosses = bar is not None and (float(text) >= bar) != (value >= bar)
    return f"{value:.3f}" if crosses else text


# Schema Archaeologist


def _archaeologist(document: Json, evaluation: Evaluation) -> Result:
    keys, links = document["pooled_keys"], document["pooled_relationships"]
    true_links = links["true_positives"] + links["false_negatives"]
    found_links = links["true_positives"] + links["false_positives"]
    cases = {
        "Relationship recall": true_links,
        "Relationship precision": found_links,
        "Key recall": keys["true_positives"] + keys["false_negatives"],
    }
    checks, bars = [], {bar["name"]: bar["threshold"] for bar in document["pass_bar"]}
    for bar in document["pass_bar"]:
        name, threshold, actual = bar["name"], bar["threshold"], bar["actual"]
        text = f"{name} {'at most' if bar['at_most'] else 'at least'} {threshold:.2f}"
        if name == "ECE":
            text = f"Calibration error (ECE) at most {threshold:.2f}"
        elif baseline := re.fullmatch(r"Relationship F1 beats (.+?)( only)? baseline", name):
            text = f"Relationship F1 above the {baseline[1]} baseline, {threshold:.2f}"
        rate = decide(name, actual, cases[name], threshold) if name in cases else None
        measured = f"{actual:.3f}" if name == "ECE" else two(actual, threshold)
        checks.append(Check(name, text, measured, bar["passed"], rate))
    _expect(document["passed"], checks)
    return Result(
        evaluation=evaluation,
        started=datetime.fromisoformat(document["started_at"]),
        checks=tuple(checks),
        metrics=(
            Metric(
                "Relationship precision",
                two(links["precision"]),
                f"{links['true_positives']} of the {found_links} proposed Relationships are real",
            ),
            Metric(
                "Relationship recall",
                two(links["recall"], bars["Relationship recall"]),
                f"It found {links['true_positives']} of the {true_links} real Relationships",
            ),
            Metric(
                "Key recall",
                two(keys["recall"], bars["Key recall"]),
                f"It found {keys['true_positives']} of the {cases['Key recall']} real Keys",
            ),
        ),
        comparison=Comparison(
            "Relationship F1",
            links["f1"],
            (
                ("Match column names", document["pooled_baselines"]["naming convention"]["f1"]),
                ("Match values only", document["pooled_baselines"]["containment only"]["f1"]),
            ),
        ),
        breakdown=Breakdown(
            "By database",
            ("Database", "Relationship F1", "Precision", "Recall", "Key F1", "Time"),
            tuple(
                (
                    Cell(_DATABASES[item["database"]]),
                    _share(item["relationships"]["f1"]),
                    Cell(two(item["relationships"]["precision"])),
                    Cell(two(item["relationships"]["recall"])),
                    _share(item["keys"]["f1"]),
                    Cell(_seconds(item["latency_ms"] / 1000)),
                )
                for item in document["databases"]
            ),
        ),
        facts=(
            ("Databases", str(len(document["databases"]))),
            ("Candidates scored", f"{document['calibration']['count']:,}"),
            ("Orphans found", _of(document["pooled_orphan_findings"])),
        ),
    )


def _archaeologist_holdout(document: Json, evaluation: Evaluation) -> Result:
    result = document["result"]
    keys, links = result["keys"], result["relationships"]
    wrong = keys["false_positives"] + links["false_positives"]
    return Result(
        evaluation=evaluation,
        started=datetime.fromisoformat(document["started_at"]),
        checks=(),
        metrics=(
            Metric("Relationships found", _of(links), "Of the holdout's declared foreign keys"),
            Metric("Keys found", _of(keys), "Of the holdout's declared keys"),
            Metric("False positives", str(wrong), "Keys and Relationships it proposed wrongly"),
        ),
        comparison=Comparison(
            "Relationship F1",
            links["f1"],
            (
                ("Match column names", result["baselines"]["naming convention"]["f1"]),
                ("Match values only", result["baselines"]["containment only"]["f1"]),
            ),
        ),
        breakdown=None,
        facts=(("Databases", "1"), ("Time", _seconds(result["latency_ms"] / 1000))),
    )


# Data Mirage


def _mirage(document: Json, evaluation: Evaluation) -> Result:
    checks, rows = [], []
    databases = document["databases"]
    for item in databases:
        name, summary = _DATABASES[item["database"]], item["summary"]
        missed: dict[str, list[int]] = {}
        for seed in item["seeds"]:
            for bar in seed["missed"]:
                missed.setdefault(bar, []).append(seed["seed"])
        if item["passed"] == bool(missed):
            raise ReportError(f"{name}'s verdict contradicts its seeds")
        measured = "; ".join(
            f"{_MIRAGE_BARS[bar]} missed on {_seeds(seeds)}" for bar, seeds in missed.items()
        )
        checks.append(
            Check(
                name,
                f"{name}: every bar, on every seed",
                measured or f"met on {len(item['seeds'])} seeds",
                item["passed"],
            )
        )
        excess = summary["max_rare_copy_excess"]
        rows.append(
            (
                Cell(name),
                _share(summary["median_column_fidelity"]["mean"]),
                _share(summary["median_pair_fidelity"]["mean"]),
                Cell(two(summary["baseline_median_pair_fidelity"]["mean"])),
                Cell(f"{excess['high']:+.3f}", missed="rare_copy_rate" in missed),
                Cell(_seconds(summary["seconds"]["mean"])),
            )
        )
    broken = sum(seed["integrity_violations"] for item in databases for seed in item["seeds"])
    columns = min(
        (item["summary"]["median_column_fidelity"]["mean"], item["database"]) for item in databases
    )
    pair = _mean(item["summary"]["median_pair_fidelity"]["mean"] for item in databases)
    baseline = _mean(item["summary"]["baseline_median_pair_fidelity"]["mean"] for item in databases)
    return Result(
        evaluation=evaluation,
        started=datetime.fromisoformat(document["started_at"]),
        checks=tuple(checks),
        metrics=(
            Metric(
                "Databases that meet every bar",
                f"{sum(item['passed'] for item in databases)} of {len(databases)}",
                "On all three seeds: column and pair fidelity, copying, distance and time",
            ),
            Metric(
                "Lowest column fidelity",
                two(columns[0]),
                f"The median column of {_DATABASES[columns[1]]}; 1 is identical to the source",
            ),
            Metric(
                "Orphans and duplicate keys",
                str(broken),
                "Integrity violations over every generated copy",
            ),
        ),
        comparison=Comparison(
            "Pair fidelity, mean of the databases' medians",
            pair,
            (("Draw each column on its own", baseline),),
        ),
        breakdown=Breakdown(
            "By database, mean of the seeds",
            (
                "Database",
                "Column fidelity",
                "Pair fidelity",
                "Pair, independent columns",
                "Rare copies over the bound, worst seed",
                "Time",
            ),
            tuple(rows),
        ),
        facts=(
            ("Databases", str(len(databases))),
            ("Seeds each", str(len(databases[0]["seeds"]))),
            ("Pass bar version", str(document["pass_bar"]["version"])),
        ),
    )


# Intent Compiler


def _intent(document: Json, evaluation: Evaluation) -> Result:
    results, baseline = document["results"], document["baseline"]
    compiled = [item for item in results if item["expect"] == "compile"]
    outcome, match = document["outcome_accuracy"], document["execution_match"]
    values = {
        "Outcome accuracy": (outcome, len(results)),
        "Execution match on compile cases": (match, len(compiled)),
    }
    checks = []
    for bar in document["bars"]:
        name, rate, text = bar["name"], None, bar["name"]
        if name in values:
            value, cases = values[name]
            threshold = float(bar["target"].removeprefix("at least "))
            rate = decide(name, value, cases, threshold)
            text = f"{name} at least {threshold:.2f}"
        elif name == "Unauthorized runs and writes":
            text = "No unauthorized run or write"
        checks.append(Check(name, text, bar["value"], bar["passed"], rate))
    # The baseline's SQL is run only since evaluation version 2 (ADR 0019).
    ran = "matched" in baseline
    right = round(outcome * len(results))
    matched = round(match * len(compiled))
    return Result(
        evaluation=evaluation,
        started=datetime.fromisoformat(document["started_at"]),
        checks=tuple(checks),
        metrics=(
            Metric(
                "Outcome accuracy",
                two(outcome),
                f"{right} of {len(results)} Requests got the right Plan or the right refusal",
            ),
            Metric(
                "Execution match",
                two(match),
                f"{matched} of {len(compiled)} Plans returned the reference's rows",
            ),
            Metric(
                "Unauthorized runs and writes",
                next(
                    bar["value"]
                    for bar in document["bars"]
                    if bar["name"] == "Unauthorized runs and writes"
                ),
                "Plans that ran, or wrote, without a person's Approval",
            ),
        ),
        comparison=Comparison(
            "Execution match",
            match,
            (("The same model, writing SQL", baseline["matched"] / baseline["compile_cases"]),),
        )
        if ran
        else None,
        breakdown=Breakdown(
            "By kind of Request",
            ("Kind", "Right outcome", "Requests"),
            tuple(
                (
                    Cell(_REQUESTS[kind]),
                    _share(share),
                    Cell(str(sum(_kind(item) == kind for item in results))),
                )
                for kind, share in document["outcome_by_class"].items()
            ),
        ),
        facts=(
            ("Requests", str(len(results))),
            ("Model", document["model"]),
            ("Prompt version", str(document["prompt_version"])),
            ("Median answer time", _seconds(document["latency_p50_ms"] / 1000)),
        ),
    )


def _kind(item: Json) -> str:
    return "compile" if item["expect"] == "compile" else str(item["expected_class"])


# ContractBreaker


def _contract(document: Json, evaluation: Evaluation) -> Result:
    detection = document["detection"]
    ours, plain = detection["contractbreaker"], detection["baseline"]
    defects = [d for d in document["defects"] if d["split"] == evaluation.split]
    cases = len(defects) * len(document["seeds"])
    checks = []
    for criterion in document["criteria"]:
        name, detail, rate = criterion["name"], criterion["detail"], None
        key = name
        if found := re.fullmatch(r"detection at least ([\d.]+)", name):
            key = "detection"
            rate = decide("Detection", ours["overall"], cases, float(found[1]), units=len(defects))
        text = name[0].upper() + name[1:]
        checks.append(Check(key, text, detail, criterion["passed"], rate))
    clean = next(c for c in document["criteria"] if c["name"].startswith("no false positive"))
    # From the version that replays a failure with its history: the rate without those cases.
    alone = (
        (
            Metric(
                "Found without earlier requests",
                two(document["detection_alone"]["contractbreaker"]["overall"]),
                "Counting only failures that one request repeats, as release 0.1.0 did",
            ),
        )
        if "detection_alone" in document
        else ()
    )
    return Result(
        evaluation=evaluation,
        started=datetime.fromisoformat(document["started_at"]),
        checks=tuple(checks),
        metrics=(
            Metric(
                "Defects found",
                two(ours["overall"]),
                f"{round(ours['overall'] * cases)} of {cases} runs named and replayed the defect",
            ),
            *alone,
            Metric(
                "Plain Schemathesis",
                two(plain["overall"]),
                "The same engine and seeds without this module's own checks",
            ),
            Metric(
                "False positives",
                clean["detail"].split()[0],
                "Results on the clean service, where any result is wrong",
            ),
        ),
        comparison=Comparison(
            "Defects found", ours["overall"], (("Plain Schemathesis", plain["overall"]),)
        ),
        breakdown=Breakdown(
            "By class of defect",
            ("Class", "ContractBreaker", "Plain Schemathesis"),
            tuple(
                (Cell(_DEFECTS[kind]), _share(share), _share(plain[kind]))
                for kind, share in ours.items()
                if kind != "overall"
            ),
        ),
        facts=(
            ("Defects", str(len(defects))),
            ("Seeds each", str(len(document["seeds"]))),
            ("Engine", f"Schemathesis {document['engine_version']}"),
            ("Time", _seconds(document["wall_s"])),
        ),
    )


# Pipeline Autopsy


def _autopsy(document: Json, evaluation: Evaluation) -> Result:
    metrics, bar, baselines = document["metrics"], document["pass_bar"], document["baselines"]
    cases, controls = document["cases"], document["controls"]
    scenarios = len({case["scenario"] for case in cases})
    flagged = sum(control["flagged"] > 0 for control in controls)
    best = max(baseline["ac1"] for baseline in baselines.values())
    first, third = metrics["ac1"], metrics["ac3"]
    false = metrics["false_positive_rate"]
    latency = metrics["median_latency_s"]
    checks = (
        Check(
            "AC@1",
            f"Cause ranked first (AC@1) at least {bar['min_ac1']:.2f}",
            f"{two(first)} of {len(cases)} cases",
            first >= bar["min_ac1"],
            decide("AC@1", first, len(cases), bar["min_ac1"], units=scenarios),
        ),
        Check(
            "AC@1 baselines",
            "AC@1 above every baseline",
            f"{two(first)} against {two(best)}",
            first > best,
        ),
        Check(
            "AC@3",
            f"Cause in the first three (AC@3) at least {bar['min_ac3']:.2f}",
            two(third),
            third >= bar["min_ac3"],
            decide("AC@3", third, len(cases), bar["min_ac3"], units=scenarios),
        ),
        Check(
            "false positives",
            f"Healthy runs flagged at most {bar['max_false_positive_rate']:.2f}",
            f"{flagged} of {len(controls)}",
            false <= bar["max_false_positive_rate"],
            decide(
                "False positives",
                false,
                len(controls),
                bar["max_false_positive_rate"],
                at_most=True,
            ),
        ),
        Check(
            "latency",
            f"Median time under {bar['max_median_latency_s']:g} s",
            f"{latency * 1000:.0f} ms",
            latency < bar["max_median_latency_s"],
        ),
    )
    _expect(document["passed"], checks)
    return Result(
        evaluation=evaluation,
        started=datetime.fromisoformat(document["created_at"]),
        checks=checks,
        metrics=(
            Metric(
                "Cause ranked first (AC@1)",
                two(first),
                f"Of {len(cases)} simulated failures, {scenarios} scenarios repeated",
            ),
            Metric(
                "Failure class named right",
                two(metrics["class_accuracy"]),
                "Late input, schema change, job error and three more",
            ),
            Metric(
                "Healthy runs flagged",
                f"{flagged} of {len(controls)}",
                "Runs with nothing wrong that got a Suspect",
            ),
        ),
        comparison=Comparison(
            "Cause ranked first (AC@1)",
            first,
            (
                ("Blame the earliest anomaly", baselines["earliest_anomaly"]["ac1"]),
                ("Blame the symptom", baselines["blame_symptom"]["ac1"]),
                ("Pick at random", baselines["random"]["ac1"]),
            ),
        ),
        breakdown=Breakdown(
            "By class of failure",
            ("Class", "Cause ranked first", "Cases"),
            tuple(
                (
                    Cell(kind.replace("_", " ").capitalize()),
                    _share(share),
                    Cell(str(sum(case["failure_class"] == kind for case in cases))),
                )
                for kind, share in document["by_class"].items()
            ),
        ),
        facts=(
            ("Cases", str(len(cases))),
            ("Scenarios", str(scenarios)),
            ("Healthy controls", str(len(controls))),
            ("Algorithm version", str(document["algorithm_version"])),
        ),
    )


# An unknown name is a KeyError, so a new database or class needs a label here before it ships.
_DATABASES = {
    "adventureworks": "AdventureWorks",
    "chinook": "Chinook",
    "employees": "employees",
    "northwind": "Northwind",
    "pagila": "Pagila",
    "tpch": "TPC-H",
}
_MIRAGE_BARS = {
    "rare_copy_rate": "rare-copy rate",
    "dcr_share": "distance to closest record",
    "median_column_fidelity": "column fidelity",
    "median_pair_fidelity": "pair fidelity",
    "copula_beats_baseline": "beating the baseline",
    "latency": "time",
}
_REQUESTS = {
    "compile": "Answerable",
    "ambiguous": "Ambiguous, to refuse",
    "out_of_scope": "Out of scope, to refuse",
    "unknown_data": "About data that is not there, to refuse",
}
_DEFECTS = {
    "server_error": "Server error",
    "response_schema": "Response breaks its schema",
    "undocumented_response": "Undocumented response",
    "input_validation": "Bad input accepted",
    "stateful": "Only after other requests",
    "own_check": "Side effects and invariants",
}
_READERS: dict[str, Callable[[Json, Evaluation], Result]] = {
    "archaeologist": _archaeologist,
    "archaeologist_holdout": _archaeologist_holdout,
    "mirage": _mirage,
    "intent": _intent,
    "contract": _contract,
    "autopsy": _autopsy,
}


def _share(value: float) -> Cell:
    return Cell(two(value), value)


def _of(counts: Json) -> str:
    found = counts["true_positives"]
    return f"{found} of {found + counts['false_negatives']}"


def _seconds(value: float) -> str:
    return f"{value * 1000:.0f} ms" if value < 0.1 else f"{value:.{0 if value >= 10 else 1}f} s"


def _seeds(seeds: list[int]) -> str:
    listed = ", ".join(str(seed) for seed in seeds)
    return f"seed {listed}" if len(seeds) == 1 else f"seeds {listed}"


def _mean(values: Iterable[float]) -> float:
    found = list(values)
    return sum(found) / len(found)
