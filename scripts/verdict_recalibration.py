"""Recalibrating one source's scores from its Verdicts: an offline experiment only (issue #47).

    uv run python scripts/verdict_recalibration.py <out.json> [<northwind-sqlite-copy.db>]

With DATAFOUNDRY_BENCHMARK_DATABASE_URL set, every benchmark runs on PostgreSQL. Without it,
Chinook and TPC-H run on SQLite, and so does Northwind when the path of its SQLite copy (the
one `prepare_sqlite_copy` makes for engine parity) is given.

Each database is held out in turn and scored by the fold model fit on the others, so its
Verdicts never reach the model that scores it. Verdicts are simulated from ground truth on a
random fraction of the claims that the fold model's run selects, because a person can only
judge a claim the report shows: accept when the claim is true or undeclared but valid, reject
otherwise. They then change only that database's own scores, in four arms:

- fold model: Verdicts unused, as `analyze` does today;
- suppress: rejected claims are taken out before selection, so a rival can win instead;
- shift: suppress, plus a per-source shift of the logit, fit on the Verdicts;
- platt: suppress, plus a per-source slope and shift (Platt scaling), fit on the Verdicts.

Every arm is scored on what got no Verdict: precision, recall and F1 after selection, ECE and
log loss over the remaining candidates, and ECE over the remaining claims. Nothing ships: the
scoring path, the model and `analyze` are unchanged.
"""

import json
import logging
import os
import random
import statistics
import sys
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from math import ceil
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
from sklearn.metrics import log_loss

from schema_archaeologist import api
from schema_archaeologist.application.analysis import (
    Phases,
    Scored,
    algorithm_version,
    score_inference,
)
from schema_archaeologist.domain.runs import RunConfig
from schema_archaeologist.domain.scoring import (
    Coefficients,
    Score,
    ScoredKey,
    ScoredRelationship,
    ScoringModel,
)
from schema_archaeologist.domain.selection import Selection, select
from schema_archaeologist.evaluation import harness, metrics, training
from schema_archaeologist.evaluation.benchmarks import Benchmark, PreparedDatabase
from schema_archaeologist.evaluation.metrics import KeyId, RelationshipId, key_id
from schema_archaeologist.evaluation.postgres import identity

FRACTIONS = (0.10, 0.25, 0.50)
SEEDS = 20
ARMS = ("fold model", "suppress", "shift", "platt")
KINDS = ("key", "relationship")


def recalibrate(
    logits: Sequence[float], accepted: Sequence[bool], *, slope: bool
) -> tuple[float, float]:
    """The slope and shift that map the fold model's logit to this source's, fit on its Verdicts
    by maximum a posteriori with a standard normal prior centred on no change (slope 1, shift
    0), so that a handful of Verdicts moves the scores only a little. Without `slope`, only the
    shift is fit."""
    z = np.asarray(logits, dtype=float)
    y = np.asarray(accepted, dtype=float)

    def loss(theta: np.ndarray) -> float:
        a, b = (theta[0], theta[1]) if slope else (1.0, theta[0])
        t = a * z + b
        return float(np.sum(np.logaddexp(0.0, t) - y * t) + ((a - 1.0) ** 2 + b**2) / 2)

    fitted = minimize(loss, [1.0, 0.0] if slope else [0.0]).x
    return (float(fitted[0]), float(fitted[1])) if slope else (1.0, float(fitted[0]))


def _self_check() -> None:
    assert recalibrate([], [], slope=True) == (1.0, 0.0)
    assert recalibrate([2.0, 3.0], [True, True], slope=False)[1] > 0
    assert recalibrate([2.0, 3.0], [False, False], slope=False)[1] < 0
    try:  # raised, not asserted, so it holds under `python -O` (issue #147)
        _sqlite_copy(api.load_benchmark("northwind"), Path("northwind.db"))
    except SystemExit:
        pass
    else:
        raise SystemExit("Self-check: a SQLite file that is not the Northwind copy was taken.")


def _logit(coefficients: Coefficients, score: Score) -> float:
    return coefficients.intercept + sum(score.contributions.values())


def _moved(score: Score, logit: float, slope: float, shift: float) -> Score:
    return score.model_copy(update={"confidence": float(expit(slope * logit + shift))})


def _key(s: ScoredKey) -> KeyId:
    return key_id(s.key.asset, s.key.columns)


@dataclass(frozen=True)
class Verdicts:
    """Simulated Verdicts by candidate identity: True accepts, False rejects."""

    keys: dict[KeyId, bool]
    relationships: dict[RelationshipId, bool]


def _simulate(
    selection: Selection, benchmark: Benchmark, fraction: float, rng: random.Random
) -> Verdicts:
    truth = benchmark.ground_truth
    true_keys = {key_id(k.asset, k.columns) for k in truth.keys}
    valid_links = {harness._declared_link(r) for r in truth.relationships} | {
        harness._declared_link(n.relationship) for n in benchmark.undeclared_but_valid.relationships
    }
    keys = [key_id(k.asset, k.columns) for k in selection.keys]
    links = harness._selected_links(selection)
    return Verdicts(
        keys={k: k in true_keys for k in rng.sample(keys, ceil(fraction * len(keys)))},
        relationships={r: r in valid_links for r in rng.sample(links, ceil(fraction * len(links)))},
    )


def _fit[T: Hashable](
    verdicts: Mapping[T, bool], logits: Mapping[T, float], arm: str
) -> tuple[float, float]:
    if arm == "suppress":
        return 1.0, 0.0
    judged = list(verdicts)
    return recalibrate(
        [logits[j] for j in judged], [verdicts[j] for j in judged], slope=arm == "platt"
    )


def _with_verdicts(
    scored: Scored, model: ScoringModel, verdicts: Verdicts, arm: str
) -> tuple[Scored, dict[str, tuple[float, float]]]:
    """The source's scores once its Verdicts are used, and the slope and shift fit per kind."""
    if arm == "fold model":
        return scored, {kind: (1.0, 0.0) for kind in KINDS}
    key_logits = {_key(s): _logit(model.keys, s.score) for s in scored.keys}
    link_logits = {
        harness._link_id(s): _logit(model.relationships, s.score) for s in scored.relationships
    }
    key_fit = _fit(verdicts.keys, key_logits, arm)
    link_fit = _fit(verdicts.relationships, link_logits, arm)
    keys = [
        ScoredKey(key=s.key, score=_moved(s.score, key_logits[_key(s)], *key_fit))
        for s in scored.keys
        if verdicts.keys.get(_key(s)) is not False
    ]
    relationships = [
        ScoredRelationship(
            containment=s.containment,
            score=_moved(s.score, link_logits[harness._link_id(s)], *link_fit),
        )
        for s in scored.relationships
        if verdicts.relationships.get(harness._link_id(s)) is not False
    ]
    return Scored(keys=keys, relationships=relationships), {
        "key": key_fit,
        "relationship": link_fit,
    }


@dataclass(frozen=True)
class Measure:
    """One database's results on the claims and candidates that got no Verdict."""

    scores: dict[str, metrics.Score]
    candidates: dict[str, list[tuple[float, bool]]]
    claims: dict[str, list[tuple[float, bool]]]


def _measure(
    scored: Scored, selection: Selection, benchmark: Benchmark, verdicts: Verdicts
) -> Measure:
    truth = benchmark.ground_truth
    true_keys = {key_id(k.asset, k.columns) for k in truth.keys} - set(verdicts.keys)
    true_links = {harness._declared_link(r) for r in truth.relationships} - set(
        verdicts.relationships
    )
    neutral = {
        harness._declared_link(n.relationship) for n in benchmark.undeclared_but_valid.relationships
    } - true_links
    skip_links = neutral | set(verdicts.relationships)
    key_claims = {key_id(k.asset, k.columns): k.confidence for k in selection.keys}
    link_claims = {
        metrics.relationship_id(
            r.dependent_asset, r.dependent_columns, r.referenced_asset, r.referenced_columns
        ): r.confidence
        for r in selection.relationships
    }
    return Measure(
        scores={
            "key": metrics._score(set(key_claims) - set(verdicts.keys), true_keys, set())[0],
            "relationship": metrics._score(
                set(link_claims) - set(verdicts.relationships), true_links, neutral
            )[0],
        },
        candidates={
            "key": [
                (s.score.confidence, _key(s) in true_keys)
                for s in scored.keys
                if _key(s) not in verdicts.keys
            ],
            "relationship": [
                (s.score.confidence, harness._link_id(s) in true_links)
                for s in scored.relationships
                if harness._link_id(s) not in skip_links
            ],
        },
        claims={
            "key": [(p, k in true_keys) for k, p in key_claims.items() if k not in verdicts.keys],
            "relationship": [
                (p, r in true_links) for r, p in link_claims.items() if r not in skip_links
            ],
        },
    )


def _summary(measures: Sequence[Measure]) -> dict[str, float]:
    """Pooled over the databases given: counts summed, pairs joined, log loss averaged per
    database, as the feature ablation does."""
    out: dict[str, float] = {}
    for kind in KINDS:
        pooled = sum((m.scores[kind] for m in measures[1:]), measures[0].scores[kind])
        candidates = [pair for m in measures for pair in m.candidates[kind]]
        claims = [pair for m in measures for pair in m.claims[kind]]
        out[f"{kind}_precision"] = pooled.precision
        out[f"{kind}_recall"] = pooled.recall
        out[f"{kind}_f1"] = pooled.f1
        out[f"{kind}_candidate_ece"] = harness._calibration(candidates).ece
        out[f"{kind}_claim_ece"] = harness._calibration(claims).ece
        out[f"{kind}_log_loss"] = statistics.fmean(
            log_loss(
                [y for _, y in m.candidates[kind]],
                [p for p, _ in m.candidates[kind]],
                labels=[False, True],
            )
            for m in measures
        )
    return out


def _spread(runs: Sequence[Mapping[str, float]]) -> dict[str, dict[str, float]]:
    return {
        name: {
            "mean": statistics.fmean(r[name] for r in runs),
            "sd": statistics.pstdev(r[name] for r in runs),
        }
        for name in runs[0]
    }


def _sqlite_copy(benchmark: Benchmark, path: Path) -> tuple[Benchmark, PreparedDatabase]:
    """A PostgreSQL benchmark's SQLite copy keeps its tables in `main`, not `public`. Only the
    copy `prepare_sqlite_copy` makes of this version of the benchmark is taken (issue #147)."""
    # shortcut: the copy's bytes are not reproducible, so its name, which holds the identity of
    # the benchmark it was made from, is what is checked; pin a content hash if it becomes so.
    expected = f"{benchmark.name}-from-postgres-{identity(benchmark)[:12]}.db"
    if path.name != expected:
        raise SystemExit(
            f"{path} is not the SQLite copy prepare_sqlite_copy makes of this {benchmark.name}"
            f" ({expected}); a wrong copy would give wrong numbers."
        )
    renamed = benchmark.model_dump_json().replace('"public.', '"main.')
    return Benchmark.model_validate_json(renamed), PreparedDatabase.sqlite(benchmark.name, path)


def _prepared(extra: Sequence[Path]) -> tuple[str, list[tuple[Benchmark, PreparedDatabase]]]:
    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if server_url:
        return "postgresql", [
            (b, api.prepare_postgres(b, server_url))
            for b in (api.load_benchmark(n) for n in api.benchmark_names())
        ]
    sqlite = [
        (b, PreparedDatabase.sqlite(b.name, api.prepare_benchmark(b)))
        for b in (api.load_benchmark(n) for n in ("chinook", "tpch"))
    ]
    return "sqlite", sqlite + [_sqlite_copy(api.load_benchmark("northwind"), p) for p in extra]


def main(out: Path, extra: Sequence[Path]) -> None:
    if out.exists():
        raise SystemExit(f"{out} exists; reports are never overwritten.")
    _self_check()
    engine, prepared = _prepared(extra)
    shipped, sha = api.load_model()
    config = RunConfig(model=shipped, model_sha256=sha)
    phases = Phases(logging.LoggerAdapter(harness._quiet))
    collected = [training.collect(b, d, config) for b, d in prepared]

    folds = []
    for (benchmark, _), held_out in zip(prepared, collected, strict=True):
        model = training.fit(
            [c for c in collected if c is not held_out], f"without-{benchmark.name}"
        )
        # The leakage rule of issue #47: a database's Verdicts never reach its fold model.
        # Not an assert, which `python -O` removes (issue #147).
        if benchmark.name in {t.database for t in model.trained_on}:
            raise SystemExit(f"The fold model for {benchmark.name} was trained on it.")
        scored = score_inference(held_out.inference, held_out.structure, model, phases)
        folds.append((benchmark, held_out, model, scored, _select(scored, held_out, config)))

    results: dict[str, Any] = {}
    for fraction in FRACTIONS:
        runs: dict[str, list[dict[str, float]]] = {arm: [] for arm in ARMS}
        per_database: dict[str, dict[str, list[dict[str, float]]]] = {
            b.name: {arm: [] for arm in ARMS} for b, *_ in folds
        }
        judged: dict[str, list[dict[str, float]]] = {b.name: [] for b, *_ in folds}
        for seed in range(SEEDS):
            by_arm: dict[str, list[Measure]] = {arm: [] for arm in ARMS}
            for benchmark, held_out, model, scored, selection in folds:
                rng = random.Random(f"{seed}:{fraction}:{benchmark.name}")  # noqa: S311 - reproducible
                verdicts = _simulate(selection, benchmark, fraction, rng)
                row: dict[str, float] = {
                    "key_verdicts": len(verdicts.keys),
                    "key_rejects": sum(not v for v in verdicts.keys.values()),
                    "relationship_verdicts": len(verdicts.relationships),
                    "relationship_rejects": sum(not v for v in verdicts.relationships.values()),
                }
                for arm in ARMS:
                    rescored, fit = _with_verdicts(scored, model, verdicts, arm)
                    chosen = (
                        selection if arm == "fold model" else _select(rescored, held_out, config)
                    )
                    measure = _measure(rescored, chosen, benchmark, verdicts)
                    by_arm[arm].append(measure)
                    per_database[benchmark.name][arm].append(_summary([measure]))
                    row[f"{arm}_selection_changed"] = float(_claimed(chosen) != _claimed(selection))
                    if arm in ("shift", "platt"):
                        for kind in KINDS:
                            row[f"{arm}_{kind}_slope"], row[f"{arm}_{kind}_shift"] = fit[kind]
                judged[benchmark.name].append(row)
            for arm in ARMS:
                runs[arm].append(_summary(by_arm[arm]))
        results[str(fraction)] = {
            "pooled": {arm: _spread(runs[arm]) for arm in ARMS},
            "databases": {
                name: {
                    "verdicts": {k: v["mean"] for k, v in _spread(judged[name]).items()},
                    **{arm: {k: v["mean"] for k, v in _spread(arms[arm]).items()} for arm in ARMS},
                }
                for name, arms in per_database.items()
            },
        }

    report = {
        "issue": 47,
        "engine": engine,
        "algorithm_version": algorithm_version(),
        "fractions": list(FRACTIONS),
        "seeds": SEEDS,
        "arms": list(ARMS),
        "prior": "standard normal on slope - 1 and shift (maximum a posteriori)",
        "thresholds": {
            "key": config.min_key_confidence,
            "relationship": config.min_relationship_confidence,
        },
        "benchmark_sha256": {c.database: c.sha256 for c in collected},
        "fold_models_trained_on": {
            b.name: [t.database for t in model.trained_on] for b, _, model, *_ in folds
        },
        "missed_relationships": {b.name: _missed(s, sel, b) for b, _, _, s, sel in folds},
        "results": results,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(out)


def _claimed(selection: Selection) -> set[object]:
    keys: set[object] = {key_id(k.asset, k.columns) for k in selection.keys}
    return keys | set(harness._selected_links(selection))


def _missed(scored: Scored, selection: Selection, benchmark: Benchmark) -> dict[str, Any]:
    """The true Relationships the fold model does not select: how many inference never made a
    candidate, and the fold model's confidence on the rest. A recalibration that moves no
    confidence across the threshold cannot recover them."""
    confidence = {harness._link_id(s): s.score.confidence for s in scored.relationships}
    truth = {harness._declared_link(r) for r in benchmark.ground_truth.relationships}
    missed = truth - set(harness._selected_links(selection))
    return {
        "not_candidates": sum(m not in confidence for m in missed),
        "candidate_confidences": sorted(round(confidence[m], 3) for m in missed if m in confidence),
    }


def _select(scored: Scored, collected: training.Collected, config: RunConfig) -> Selection:
    return select(
        scored.keys,
        scored.relationships,
        collected.structure,
        min_key_confidence=config.min_key_confidence,
        min_relationship_confidence=config.min_relationship_confidence,
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), [Path(p) for p in sys.argv[2:]])
