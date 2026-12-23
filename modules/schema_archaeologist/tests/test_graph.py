"""SchemaGraph, version 1: what a run's graph holds, who may use an item, and that the stored
example still loads (ADR 0020)."""

import json
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from schema_archaeologist import api
from schema_archaeologist.domain.claims import Evidence
from schema_archaeologist.domain.graph import GraphKey, GraphRelationship, build_graph
from schema_archaeologist.domain.runs import RunMetadata
from schema_archaeologist.evaluation import benchmarks, postgres

# One file for each version ever released: add the next beside it, never edit this one.
STORED = Path(__file__).parent / "fixtures" / "schema_graph_v1.json"


def _analyzed(path: Path) -> tuple[api.Adapters, api.DataSource, api.AnalysisRun]:
    adapters = api.in_memory()
    source = api.add_source(adapters, name="school", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    return adapters, source, api.analyze(adapters, source, None, trace_id="a" * 32)


def _joins(adapters: api.Adapters, run: api.AnalysisRun) -> dict[UUID, api.Claim]:
    return {c.id: c for c in api.get_claims(adapters, run.id) if c.kind in ("key", "relationship")}


def _link(graph: api.SchemaGraph, child: str, column: str) -> GraphRelationship:
    (found,) = [
        r
        for r in graph.relationships
        if (r.child_asset, r.child_columns) == (child, (column,)) and r.tier != "undecided"
    ]
    return found


def test_the_stored_version_1_example_still_loads() -> None:
    text = STORED.read_text(encoding="utf-8")
    graph = api.SchemaGraph.model_validate_json(text)
    # exclude_unset: an optional field added later leaves this example as it is.
    assert json.loads(graph.model_dump_json(exclude_unset=True)) == json.loads(text)
    assert [k.use for k in graph.keys] == ["accepted", "declared"]
    assert [r.use for r in graph.relationships] == ["selected", None, None]


def test_a_reader_ignores_an_unknown_field_and_refuses_an_unknown_version() -> None:
    stored = json.loads(STORED.read_text(encoding="utf-8"))
    newer = stored | {"added_later": True}
    newer["keys"] = [stored["keys"][0] | {"added_later": True}, stored["keys"][1]]
    assert api.SchemaGraph.model_validate(newer) == api.SchemaGraph.model_validate(stored)
    with pytest.raises(ValidationError, match=r"schema_version\n  Input should be 1"):
        api.SchemaGraph.model_validate(stored | {"schema_version": 2})


@pytest.mark.parametrize(
    ("origin", "tier", "decision", "use"),
    [
        ("inferred", "selected", "none", "selected"),
        ("inferred", "selected", "accepted", "accepted"),
        ("inferred", "selected", "rejected", None),
        ("inferred", "undecided", "none", None),
        ("inferred", "undecided", "accepted", "accepted"),
        ("inferred", "undecided", "rejected", None),
        ("both", "selected", "none", "declared"),
        ("both", "undecided", "none", "declared"),
        ("both", "selected", "rejected", "declared"),
        ("declared", None, "none", "declared"),
        ("declared", None, "rejected", "declared"),
    ],
)
def test_the_consumer_rule(origin: str, tier: str | None, decision: str, use: str | None) -> None:
    claim: dict[str, Any] = {"tier": tier, "confidence": 0.7, "claim_id": uuid4()}
    if tier is None:
        claim = dict.fromkeys(claim)
    item: dict[str, Any] = {"origin": origin, "decision": decision, **claim}
    key = GraphKey(asset="main.t", columns=("a", "b"), **item)
    link = GraphRelationship(
        child_asset="main.t",
        child_columns=("a", "b"),
        parent_asset="main.u",
        parent_columns=("a", "b"),
        **item,
    )
    assert key.use == link.use == use


def test_a_claimed_item_links_to_its_evidence() -> None:
    stored = json.loads(STORED.read_text(encoding="utf-8"))
    for item in stored["keys"]:
        other = "inferred" if item["origin"] == "declared" else "declared"
        with pytest.raises(ValidationError, match="all null when the origin is 'declared'"):
            GraphKey.model_validate(item | {"origin": other})


def _of_tier(graph: api.SchemaGraph, tier: str) -> list[GraphKey | GraphRelationship]:
    items: list[GraphKey | GraphRelationship] = [*graph.keys, *graph.relationships]
    return [i for i in items if i.tier == tier]


def test_the_graph_holds_the_claims_the_run_selected_and_marks_the_undecided_ones(
    school: tuple[benchmarks.Benchmark, Path],
) -> None:
    adapters, source, run = _analyzed(school[1])
    graph = api.schema_graph(adapters, run.id)
    claims = _joins(adapters, run)
    undecided = _of_tier(graph, "undecided")
    assert {i.claim_id for i in undecided} == {
        c.id for c in api.build_report(adapters, run.id).undecided
    }
    assert undecided
    assert all(i.use is None for i in undecided)
    items = _of_tier(graph, "selected")
    assert {i.claim_id for i in items} == set(claims)
    assert len(items) == len(claims)
    assert len(items) + len(undecided) == len(graph.keys) + len(graph.relationships)
    for item in items:
        assert item.claim_id is not None
        assert item.confidence == claims[item.claim_id].confidence
        assert (item.origin, item.tier, item.decision) == ("inferred", "selected", "none")

    composite = [k for k in graph.keys if k.asset == "main.enrolment" and k.tier == "selected"]
    assert [set(k.columns) for k in composite] == [{"student_id", "course_id"}]
    assert (graph.source_id, graph.snapshot_id) == (source.id, run.snapshot_id)
    assert (graph.run_id, graph.code_version) == (run.id, run.algorithm_version)
    roles = [c for c in api.get_claims(adapters, run.id) if isinstance(c, api.InferredRole)]
    assert {(a.name, a.role, a.claim_id) for a in graph.assets} == {
        (c.asset, c.role, c.id) for c in roles
    }
    assert {a.name: a.row_count for a in graph.assets}["main.enrolment"] == 360
    checks = run.metadata.checks
    assert checks is not None
    assert graph.coverage is not None
    joins = [checks["composite_key"], checks["relationship"]]
    assert graph.coverage.checked == sum(c.checked for c in joins) > 0


def test_a_declared_item_keeps_its_verdict_when_a_later_run_does_not_claim_it(
    school: tuple[benchmarks.Benchmark, Path],
) -> None:
    adapters, source, run = _analyzed(school[1].with_name("school.db"))
    graph = api.schema_graph(adapters, run.id)
    declared = _link(graph, "main.course", "teacher_id")
    assert (declared.origin, declared.decision) == ("both", "none")
    assert declared.claim_id is not None
    (role,) = [a for a in graph.assets if a.name == "main.course"]
    assert role.claim_id is not None

    api.record_verdict(adapters, declared.claim_id, "accept", decided_by="ana")
    assert _link(api.schema_graph(adapters, run.id), "main.course", "teacher_id").use == "accepted"
    # The latest Verdict counts, and a reject keeps the claim out of the next run.
    api.record_verdict(adapters, declared.claim_id, "reject", decided_by="ana")
    api.record_verdict(adapters, role.claim_id, "reject", decided_by="ana")
    second = api.analyze(adapters, source, None, trace_id="b" * 32)
    graph = api.schema_graph(adapters, second.id)
    again = _link(graph, "main.course", "teacher_id")
    assert (again.origin, again.decision, again.claim_id) == ("declared", "rejected", None)
    assert again.use == "declared"
    (role,) = [a for a in graph.assets if a.name == "main.course"]
    assert (role.role, role.claim_id) == (None, None)


# A Key of main.p over these columns, or a Relationship pairing main.c's columns with them.
Subject = tuple[str, tuple[str, ...]]
_COLUMNS = st.sampled_from([("a",), ("b",), ("a", "b"), ("b", "a")])


def _built(
    declared: Sequence[Subject], claimed: Sequence[Subject], tier: str = "selected"
) -> tuple[api.SchemaGraph, set[UUID]]:
    structure = api.SnapshotStructure.model_validate(
        {
            "assets": [],
            "keys": [
                {"asset": "main.p", "columns": c, "kind": kind}
                for kind, c in declared
                if kind != "relationship"
            ],
            "relationships": [
                {"from_asset": "main.c", "from_columns": c, "to_asset": "main.p", "to_columns": c}
                for kind, c in declared
                if kind == "relationship"
            ],
        }
    )
    rest: dict[str, Any] = {
        "confidence": 0.9,
        "matches_declared": False,
        "evidence": Evidence(),
        "tier": tier,
    }
    claims = [
        api.InferredKey(id=uuid4(), asset="main.p", columns=c, **rest)
        if kind == "key"
        else api.InferredRelationship(
            id=uuid4(),
            dependent_asset="main.c",
            dependent_columns=c,
            referenced_asset="main.p",
            referenced_columns=c,
            **rest,
        )
        for kind, c in claimed
    ]
    snapshot = api.SchemaSnapshot(
        id=UUID(int=1),
        data_source_id=UUID(int=2),
        taken_at=datetime(2026, 12, 23, tzinfo=UTC),
        content_hash=structure.content_hash(),
        structure=structure,
    )
    run = api.AnalysisRun.model_construct(
        id=UUID(int=3), algorithm_version="0.2.0", metadata=RunMetadata(trace_id="a" * 32)
    )
    return build_graph(snapshot, run, claims, {}), {c.id for c in claims}


@given(
    declared=st.lists(
        st.tuples(st.sampled_from(["primary", "unique", "relationship"]), _COLUMNS), unique=True
    ),
    # A run claims each subject once.
    claimed=st.lists(
        st.tuples(st.sampled_from(["key", "relationship"]), _COLUMNS),
        unique_by=lambda s: (s[0], frozenset(s[1])),
    ),
)
def test_each_subject_is_one_item_whose_origin_says_who_stated_it(
    declared: list[Subject], claimed: list[Subject]
) -> None:
    graph, claim_ids = _built(declared, claimed)
    items: list[tuple[str, frozenset[str], GraphKey | GraphRelationship]] = [
        *(("key", frozenset(k.columns), k) for k in graph.keys),
        *(("relationship", frozenset(r.child_columns), r) for r in graph.relationships),
    ]
    in_schema = {
        ("relationship" if kind == "relationship" else "key", frozenset(c)) for kind, c in declared
    }
    in_run = {(kind, frozenset(c)) for kind, c in claimed}
    assert len(items) == len(in_schema | in_run)
    assert {i.claim_id for _, _, i in items if i.claim_id} == claim_ids
    origins = {(True, True): "both", (True, False): "declared", (False, True): "inferred"}
    for kind, columns, item in items:
        subject = (kind, columns)
        assert item.origin == origins[subject in in_schema, subject in in_run]


def test_the_column_order_kept_is_the_one_data_mirage_has_always_used() -> None:
    lower, higher = ("a", "b"), ("b", "a")
    # A Key keeps its declared order, and a primary key's before a unique constraint's.
    for declared in ([("primary", higher)], [("primary", higher), ("unique", lower)]):
        (key,) = _built(declared, [("key", lower)])[0].keys
        assert key.columns == higher
    # A Relationship keeps the lower order, whoever stated it.
    for stated, claimed in ((lower, higher), (higher, lower)):
        graph, _ = _built([("relationship", stated)], [("relationship", claimed)])
        (link,) = graph.relationships
        assert link.child_columns == link.parent_columns == lower
    # An undecided claim changes nothing about a declared item but its Evidence.
    graph, _ = _built([("relationship", higher)], [("relationship", lower)], tier="undecided")
    (link,) = graph.relationships
    assert (link.child_columns, link.tier, link.use) == (higher, "undecided", "declared")


def test_a_failed_run_has_no_graph_and_an_older_run_no_coverage(
    school: tuple[benchmarks.Benchmark, Path],
) -> None:
    adapters, _, run = _analyzed(school[1])
    failed = run.model_copy(update={"id": uuid4(), "status": "failed"})
    adapters.runs.add(failed, [])
    with pytest.raises(api.CatalogError, match="failed; it has no claims"):
        api.schema_graph(adapters, failed.id)
    uncounted = run.metadata.model_copy(update={"checks": None})
    older = run.model_copy(update={"id": uuid4(), "metadata": uncounted})
    adapters.runs.add(older, [])
    assert api.schema_graph(adapters, older.id).coverage is None


def test_the_graph_names_the_commit_its_run_stored(
    school: tuple[benchmarks.Benchmark, Path],
) -> None:
    adapters, source, without = _analyzed(school[1])
    run = api.analyze(adapters, source, None, trace_id="b" * 32, code_commit="c" * 40)
    assert api.schema_graph(adapters, run.id).code_commit == "c" * 40
    assert api.schema_graph(adapters, without.id).code_commit is None


@pytest.mark.benchmark
@pytest.mark.parametrize("name", benchmarks.benchmark_names())
def test_a_benchmarks_graph_holds_exactly_its_selected_claims(name: str) -> None:
    benchmark = benchmarks.load_benchmark(name)
    if benchmark.source.kind == "postgres_dump":
        server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
        if not server_url:
            pytest.skip("DATAFOUNDRY_BENCHMARK_DATABASE_URL is not set.")
        prepared = postgres.prepare_postgres(benchmark, server_url)
    else:
        prepared = benchmarks.PreparedDatabase.sqlite(name, benchmarks.prepare(benchmark))
    adapters = api.in_memory()
    adapters.sources.add(prepared.source)
    api.take_snapshot(adapters, prepared.source, prepared.password)
    run = api.analyze(adapters, prepared.source, prepared.password, trace_id="a" * 32)
    graph = api.schema_graph(adapters, run.id)
    found = [i.claim_id for i in _of_tier(graph, "selected")]
    assert len(found) == len(set(found))
    assert set(found) == set(_joins(adapters, run))
    assert all(i.use is None for i in _of_tier(graph, "undecided"))
