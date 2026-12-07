"""Verdicts: recorded against a claim, shown on later claims with the same subject, and a
rejected claim is not selected again in later runs of its DataSource (ticket 017)."""

import random
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist import api
from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.claims import Rival, key_subject_key
from schema_archaeologist.domain.profiles import Containment, InclusionCandidate
from schema_archaeologist.domain.scoring import Score, ScoredKey, ScoredRelationship, ScoringModel
from schema_archaeologist.domain.selection import select
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.domain.verdicts import (
    candidate_subject,
    latest_by_subject,
    suppress_rejected,
)
from schema_archaeologist.evaluation import benchmarks, training

T0 = datetime(2026, 11, 29, tzinfo=UTC)


def _verdict(subject: str, minutes: int, decision: api.Decision = "accept") -> api.Verdict:
    return api.Verdict(
        id=uuid4(),
        claim_id=uuid4(),
        run_id=uuid4(),
        data_source_id=UUID(int=1),
        subject_key=subject,
        decision=decision,
        decided_by="tester",
        decided_at=T0 + timedelta(minutes=minutes),
    )


@given(
    st.lists(st.tuples(st.sampled_from("abc"), st.integers(0, 50)), min_size=1, max_size=20),
    st.randoms(),
)
def test_the_latest_verdict_counts_whatever_the_order(
    entries: list[tuple[str, int]], shuffle: random.Random
) -> None:
    verdicts = [_verdict(subject, minutes) for subject, minutes in entries]
    latest = latest_by_subject(verdicts)
    shuffled = list(verdicts)
    shuffle.shuffle(shuffled)

    assert latest_by_subject(shuffled) == latest
    assert set(latest) == {s for s, _ in entries}
    for subject, chosen in latest.items():
        assert chosen.decided_at == max(v.decided_at for v in verdicts if v.subject_key == subject)


def _key(asset: str, columns: tuple[str, ...], confidence: float) -> ScoredKey:
    score = Score(confidence=confidence, features={"n": 1.0}, contributions={"n": confidence})
    return ScoredKey(key=KeyCandidate(asset=asset, columns=columns), score=score)


def _link(dependent: str, column: str, referenced: str, confidence: float) -> ScoredRelationship:
    candidate = InclusionCandidate(
        dependent_asset="s.c",
        dependent_columns=(dependent,),
        referenced_asset=referenced,
        referenced_columns=(column,),
    )
    score = Score(confidence=confidence, features={"n": 1.0}, contributions={"n": confidence})
    return ScoredRelationship(
        containment=Containment(candidate=candidate, dependent_distinct=10, missing_distinct=0),
        score=score,
    )


def _candidates(
    confidences: list[float],
) -> tuple[list[ScoredKey], list[ScoredRelationship]]:
    keys = [
        _key("s.a", ("id",), confidences[0]),
        _key("s.a", ("id", "x"), confidences[1]),
        _key("s.b", ("id",), confidences[2]),
    ]
    links = [
        _link("a_id", "id", "s.a", confidences[3]),
        _link("a_id", "id", "s.b", confidences[4]),
        _link("b_id", "id", "s.b", confidences[5]),
    ]
    return keys, links


def _rejects(subjects: set[str]) -> dict[str, api.Verdict]:
    return {s: _verdict(s, 0, "reject") for s in subjects}


@given(
    st.lists(st.floats(0, 1), min_size=6, max_size=6),
    st.sets(st.integers(0, 5)),
    st.floats(0, 1),
)
def test_a_rejected_subject_is_never_selected_nor_a_relationship_to_a_rejected_key(
    confidences: list[float], picked: set[int], threshold: float
) -> None:
    keys, links = _candidates(confidences)
    everything: list[ScoredKey | ScoredRelationship] = [*keys, *links]
    rejected = {candidate_subject(everything[i]) for i in picked}
    latest = _rejects(rejected)

    kept_keys, on_keys = suppress_rejected(keys, latest, threshold)
    kept_links, on_links = suppress_rejected(links, latest, threshold)
    selection = select(
        kept_keys,
        kept_links,
        SnapshotStructure(assets=()),
        min_key_confidence=threshold,
        min_relationship_confidence=threshold,
    )

    assert not {k.subject_key for k in selection.keys} & rejected
    for link in selection.relationships:
        assert link.subject_key not in rejected
        assert key_subject_key(link.referenced_asset, link.referenced_columns) not in rejected
    kept: list[ScoredKey | ScoredRelationship] = [*kept_keys, *kept_links]
    for before, after in zip(everything, kept, strict=True):
        assert after.score.confidence <= before.score.confidence
        if candidate_subject(before) not in rejected:
            assert after == before
    assert len(on_keys) + len(on_links) <= len(picked)


def test_a_rejected_key_loses_to_its_rival_and_shows_both_scores_among_its_rivals() -> None:
    keys, links = _candidates([0.9, 0.7, 0.8, 0.95, 0.6, 0.2])
    rejected = _rejects({"key:s.a(id)", "relationship:s.c(a_id)->s.b(id)"})
    kept_keys, on_keys = suppress_rejected(keys, rejected, 0.5)
    kept_links, on_links = suppress_rejected(links, rejected, 0.5)

    assert on_keys == [rejected["key:s.a(id)"].id]
    assert on_links == [rejected["relationship:s.c(a_id)->s.b(id)"].id]
    selection = select(
        kept_keys,
        kept_links,
        SnapshotStructure(assets=()),
        min_key_confidence=0.5,
        min_relationship_confidence=0.5,
    )
    assert [k.subject_key for k in selection.keys] == ["key:s.a(id, x)", "key:s.b(id)"]
    (shown,) = selection.keys[0].evidence.rivals
    assert (shown.subject, shown.original_confidence) == ("s.a (id)", 0.9)
    assert shown.confidence < 0.5
    assert shown.confidence == pytest.approx(0.5)
    # s.c (a_id) -> s.a (id) needs the rejected Key, and the other option was rejected itself.
    assert selection.relationships == []


def test_only_a_reject_that_counts_lowers_a_candidate() -> None:
    keys, links = _candidates([0.9, 0.7, 0.8, 0.95, 0.6, 0.3])
    latest = latest_by_subject(
        [
            _verdict("key:s.a(id)", 0, "reject"),
            _verdict("key:s.a(id)", 1, "accept"),  # a later accept undoes the reject
            _verdict("key:s.b(id)", 0, "accept"),
            _verdict(candidate_subject(links[2]), 0, "reject"),
        ]
    )

    assert suppress_rejected(keys, latest, 0.5) == (keys, [])
    # Already below the threshold: nothing to lower, so the Verdict did not shape the run.
    assert suppress_rejected(links, latest, 0.5) == (links, [])


@pytest.fixture
def analyzed(tmp_path: Path) -> tuple[api.Adapters, api.DataSource, api.AnalysisRun]:
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            CREATE TABLE customer (customer_id INTEGER PRIMARY KEY, email TEXT);
            CREATE TABLE orders (order_id INTEGER PRIMARY KEY, customer_id INTEGER);
        """)
        connection.executemany(
            "INSERT INTO customer VALUES (?, ?)", [(i, f"c{i}") for i in range(20)]
        )
        connection.executemany("INSERT INTO orders VALUES (?, ?)", [(i, i % 20) for i in range(60)])
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    return adapters, source, api.analyze(adapters, source, None, trace_id="a" * 32)


def _subjects(adapters: api.Adapters, run: api.AnalysisRun) -> set[str]:
    return {c.subject_key for c in api.get_claims(adapters, run.id)}


def test_a_rejected_claim_is_not_selected_again_until_a_later_accept(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
) -> None:
    adapters, source, first = analyzed
    link = next(c for c in api.get_claims(adapters, first.id) if c.kind == "relationship")
    rejected = api.record_verdict(adapters, link.id, "reject", decided_by="ana", note="coincidence")

    assert (rejected.run_id, rejected.subject_key) == (first.id, link.subject_key)
    assert api.build_report(adapters, first.id).verdicts == {link.id: rejected}
    second = api.analyze(adapters, source, None, trace_id="b" * 32)
    assert link.subject_key not in _subjects(adapters, second)
    assert second.config.verdict_ids == (rejected.id,)
    assert api.build_report(adapters, second.id).run.config.verdict_ids == (rejected.id,)
    assert second.config.model == first.config.model  # the model never sees a Verdict
    assert link in api.get_claims(adapters, first.id)  # and the stored claim is unchanged

    accepted = api.record_verdict(adapters, link.id, "accept", decided_by="ana")
    third = api.analyze(adapters, source, None, trace_id="c" * 32)
    report = api.build_report(adapters, third.id)
    (again,) = [c for c in report.claims if c.subject_key == link.subject_key]
    assert report.verdicts[again.id] == accepted
    assert again.confidence == link.confidence
    assert third.config.verdict_ids == ()


def test_a_rejected_claims_rival_can_win_and_shows_both_scores(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
) -> None:
    adapters, source, first = analyzed
    link = next(c for c in api.get_claims(adapters, first.id) if c.kind == "relationship")
    rejected = api.record_verdict(adapters, link.id, "reject", decided_by="ana")
    # orders (customer_id) -> orders (order_id) scores about 0.35: let it compete.
    config = api.RunConfig(
        model=adapters.model, model_sha256=adapters.model_sha256, min_relationship_confidence=0.3
    )
    second = api.analyze(adapters, source, None, trace_id="b" * 32, config=config)

    (winner,) = [c for c in api.get_claims(adapters, second.id) if c.kind == "relationship"]
    assert winner.subject_key == "relationship:main.orders(customer_id)->main.orders(order_id)"
    (shown,) = [r for r in winner.evidence.rivals if r.original_confidence is not None]
    assert shown.subject == link.describe()
    assert shown.original_confidence == link.confidence
    assert shown.confidence < 0.3
    assert shown.confidence == pytest.approx(0.3)
    assert second.config.verdict_ids == (rejected.id,)


def test_a_rejected_key_takes_out_the_relationships_that_reference_it(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
) -> None:
    adapters, source, first = analyzed
    claims = api.get_claims(adapters, first.id)
    key = next(c for c in claims if c.subject_key == "key:main.customer(customer_id)")
    assert any(c.kind == "relationship" and c.referenced_asset == "main.customer" for c in claims)
    rejected = api.record_verdict(adapters, key.id, "reject", decided_by="ana")

    second = api.analyze(adapters, source, None, trace_id="b" * 32)
    later = api.get_claims(adapters, second.id)
    assert key.subject_key not in {c.subject_key for c in later}
    to_customer = [
        c for c in later if c.kind == "relationship" and c.referenced_asset == "main.customer"
    ]
    assert to_customer == []
    assert second.config.verdict_ids == (rejected.id,)


def test_runs_and_rivals_stored_before_ticket_017_still_load(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
) -> None:
    _, _, first = analyzed
    stored = first.config.model_dump(mode="json")
    del stored["verdict_ids"]
    assert api.RunConfig.model_validate(stored).verdict_ids == ()
    rival = Rival.model_validate({"subject": "s.a (id)", "confidence": 0.2, "lost_on": None})
    assert rival.original_confidence is None


def test_a_stored_verdict_never_reaches_a_fold_model_or_the_shipped_model(
    tmp_path: Path, school: tuple[benchmarks.Benchmark, Path]
) -> None:
    """`eval` fits each fold model, and the model a release ships, from the benchmarks alone:
    a reject stored on one of them changes `analyze` but no fitted coefficient."""
    benchmark, stripped = school
    shipped, sha256 = api.load_model()
    config = api.RunConfig(model=shipped, model_sha256=sha256)
    tpch = benchmarks.load_benchmark("tpch")
    databases = [
        (tpch, benchmarks.PreparedDatabase.sqlite("tpch", benchmarks.prepare(tpch, tmp_path))),
        (benchmark, benchmarks.PreparedDatabase.sqlite("school", stripped)),
    ]

    def fit() -> ScoringModel:
        return training.fit([training.collect(b, d, config) for b, d in databases], "test")

    before = fit()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="school", url=f"sqlite:///{stripped.as_posix()}")
    api.take_snapshot(adapters, source, None)
    first = api.analyze(adapters, source, None, trace_id="a" * 32)
    link = next(c for c in api.get_claims(adapters, first.id) if c.kind == "relationship")
    rejected = api.record_verdict(adapters, link.id, "reject", decided_by="ana")
    second = api.analyze(adapters, source, None, trace_id="b" * 32)
    assert second.config.verdict_ids == (rejected.id,)  # the Verdict is live for `analyze`

    assert fit() == before
    assert (second.config.model, second.config.model_sha256) == (shipped, sha256)
    assert api.load_model() == (shipped, sha256)


def test_a_verdict_needs_a_known_claim(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
) -> None:
    adapters, _, _ = analyzed
    with pytest.raises(api.CatalogError, match="No claim"):
        api.record_verdict(adapters, uuid4(), "accept", decided_by="ana")


def test_verdicts_stay_in_their_data_source() -> None:
    repository = api.in_memory().verdicts
    mine = _verdict("relationship:a(x)->b(y)", 0)
    repository.add(mine)
    repository.add(mine.model_copy(update={"id": uuid4(), "data_source_id": UUID(int=2)}))

    assert repository.for_subjects(UUID(int=1), {mine.subject_key}) == [mine]
    assert repository.for_subjects(UUID(int=1), {"other"}) == []
