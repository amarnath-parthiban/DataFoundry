"""Name embeddings as a Relationship feature: an ablation experiment only (issue #48).

    uv run python scripts/embedding_ablation.py <out.json>

Needs Ollama on 127.0.0.1:11434 with `all-minilm` pulled (all-MiniLM-L6-v2), and
DATAFOUNDRY_BENCHMARK_DATABASE_URL for the PostgreSQL benchmarks. Each leave-one-database-out
fold is fit with and without `name_embedding_similarity`, built like `name_similarity` but from
the cosine of embedded name phrases. Inference runs once; only training, scoring and selection
differ, as in the feature ablation. Nothing ships: the scoring path and the model are unchanged.
"""

import json
import logging
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.metrics import log_loss

from schema_archaeologist import api
from schema_archaeologist.application.analysis import (
    Phases,
    Scored,
    algorithm_version,
    score_inference,
)
from schema_archaeologist.domain.features import RELATIONSHIP_FEATURES, FeatureContext
from schema_archaeologist.domain.names import tokens
from schema_archaeologist.domain.profiles import InclusionCandidate
from schema_archaeologist.domain.scoring import Coefficients, ScoredRelationship, score
from schema_archaeologist.domain.selection import select
from schema_archaeologist.evaluation import harness, training
from schema_archaeologist.evaluation.benchmarks import Benchmark
from schema_archaeologist.evaluation.metrics import relationship_id, score_relationships

OLLAMA = "http://127.0.0.1:11434"
MODEL = "all-minilm"
FEATURE = "name_embedding_similarity"


def _call(path: str, body: dict[str, object] | None = None) -> Any:
    """Ollama's API: a GET without a body, a POST of JSON with one."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(f"{OLLAMA}{path}", data, headers)  # noqa: S310 - fixed URL
    with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310 - fixed local URL
        return json.load(response)


def _phrase(name: str) -> str:
    return " ".join(tokens(name))


def _embed(phrases: list[str]) -> dict[str, Any]:
    vectors = np.array(_call("/api/embed", {"model": MODEL, "input": phrases})["embeddings"])
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return dict(zip(phrases, vectors, strict=True))


def _targets(context: FeatureContext, candidate: InclusionCandidate, referenced: str) -> set[str]:
    table = candidate.referenced_asset.partition(".")[2]
    spellings = context.spellings(candidate.referenced_asset, referenced)
    return spellings | {f"{table}_{s}" for s in spellings}


def similarities(collected: training.Collected) -> dict[InclusionCandidate, float]:
    """Like `name_similarity`, with the cosine of embedded phrases in place of token overlap:
    the best spelling pair per column pair, averaged over the column pairs, clipped to [0, 1]."""
    context = collected.inference.feature_context(collected.structure)
    pairs = {
        c: [
            (context.spellings(c.dependent_asset, d), _targets(context, c, r))
            for d, r in zip(c.dependent_columns, c.referenced_columns, strict=True)
        ]
        for c in (containment.candidate for containment in collected.inference.containments)
    }
    vectors = _embed(sorted({_phrase(n) for ps in pairs.values() for a, b in ps for n in a | b}))
    result = {}
    for c, ps in pairs.items():
        scores = [
            max(float(vectors[_phrase(x)] @ vectors[_phrase(y)]) for x in a for y in b)
            for a, b in ps
        ]
        result[c] = min(max(sum(scores) / len(scores), 0.0), 1.0)
    return result


def _add_feature(
    benchmark: Benchmark, collected: training.Collected, values: dict[InclusionCandidate, float]
) -> None:
    """Adds the feature to each training example, skipping neutral candidates as `collect` does."""
    neutral = {
        relationship_id(n.from_asset, n.from_columns, n.to_asset, n.to_columns)
        for n in (e.relationship for e in benchmark.undeclared_but_valid.relationships)
    }
    kept = [
        c.candidate
        for c in collected.inference.containments
        if relationship_id(*harness._parts(c.candidate)) not in neutral
    ]
    for candidate, example in zip(kept, collected.relationships, strict=True):
        example.features[FEATURE] = values[candidate]


def _with_feature(
    scored: Scored, extended: Coefficients, values: dict[InclusionCandidate, float]
) -> Scored:
    """The Relationships rescored by the extended model; the Keys as they were."""
    rescored = [
        ScoredRelationship(
            containment=s.containment,
            score=score(extended, {**s.score.features, FEATURE: values[s.containment.candidate]}),
        )
        for s in scored.relationships
    ]
    return Scored(keys=scored.keys, relationships=rescored)


def main(out: Path) -> None:
    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if not server_url:
        raise SystemExit("Set DATAFOUNDRY_BENCHMARK_DATABASE_URL.")
    if out.exists():
        raise SystemExit(f"{out} exists; reports are never overwritten.")
    shipped, sha = api.load_model()
    config = api.RunConfig(model=shipped, model_sha256=sha)
    phases = Phases(logging.LoggerAdapter(harness._quiet))
    benchmarks = [api.load_benchmark(n) for n in api.benchmark_names()]
    collected, values = [], []
    for b in benchmarks:
        c = training.collect(b, api.prepare_postgres(b, server_url), config)
        v = similarities(c)
        _add_feature(b, c, v)
        collected.append(c)
        values.append(v)

    names = (*RELATIONSHIP_FEATURES, FEATURE)
    rows: list[dict[str, Any]] = []
    pooled: dict[str, Any] = {"without": None, "with": None}
    all_pairs: dict[str, list[tuple[float, bool]]] = {"without": [], "with": []}
    for benchmark, held_out, v in zip(benchmarks, collected, values, strict=True):
        others = [c for c in collected if c is not held_out]
        base = training.fit(others, f"without-{benchmark.name}")
        extended = training._fit([c.relationships for c in others], names, "Relationship")
        plain = score_inference(held_out.inference, held_out.structure, base, phases)
        row: dict[str, Any] = {"database": benchmark.name, "weight": extended.weights[FEATURE]}
        for arm, scored in (("without", plain), ("with", _with_feature(plain, extended, v))):
            selection = select(
                scored.keys,
                scored.relationships,
                held_out.structure,
                min_key_confidence=config.min_key_confidence,
                min_relationship_confidence=config.min_relationship_confidence,
            )
            links = score_relationships(
                harness._selected_links(selection),
                benchmark.ground_truth,
                benchmark.undeclared_but_valid,
            )[0]
            pairs = harness._pairs(scored, benchmark)
            all_pairs[arm] += pairs
            pooled[arm] = links if pooled[arm] is None else pooled[arm] + links
            row[arm] = {
                "log_loss": log_loss(
                    [t for _, t in pairs], [p for p, _ in pairs], labels=[False, True]
                ),
                "precision": links.precision,
                "recall": links.recall,
                "f1": links.f1,
            }
        rows.append(row)

    total = {
        arm: {
            "relationship_f1": pooled[arm].f1,
            "relationship_recall": pooled[arm].recall,
            "ece": harness._calibration(all_pairs[arm]).ece,
            "mean_log_loss": sum(r[arm]["log_loss"] for r in rows) / len(rows),
        }
        for arm in ("without", "with")
    }
    model = next(m for m in _call("/api/tags")["models"] if m["name"].startswith(f"{MODEL}:"))
    report = {
        "feature": FEATURE,
        "embedding": {
            "model": model["name"],
            "digest": model["digest"],
            "ollama": _call("/api/version")["version"],
        },
        "algorithm_version": algorithm_version(),
        "model_sha256": sha,
        "benchmark_sha256": {c.database: c.sha256 for c in collected},
        "pooled": total,
        "delta_relationship_f1": total["with"]["relationship_f1"]
        - total["without"]["relationship_f1"],
        "delta_ece": total["with"]["ece"] - total["without"]["ece"],
        "databases": rows,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
