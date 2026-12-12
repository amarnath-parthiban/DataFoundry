"""Verdicts: recorded against a claim, shown on later claims with the same subject, and a
rejected claim is not selected again in later runs of its DataSource (ticket 017)."""

import logging
import random
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist import api
from schema_archaeologist.application.ports import StoredClaim
from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.claims import Evidence, Rival, key_subject_key
from schema_archaeologist.domain.profiles import Containment, InclusionCandidate
from schema_archaeologist.domain.scoring import Score, ScoredKey, ScoredRelationship, ScoringModel
from schema_archaeologist.domain.selection import select
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.domain.verdicts import (
    candidate_subject,
    identity,
    latest_by_identity,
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
    # Each entry is a Verdict on its own stored claim; claims on one asset share their names.
    judged = [
        pair
        for asset, minutes in entries
        for pair in _judged([_key(asset, ("id",), 0.9)], "accept", minutes)
    ]
    latest = latest_by_identity(judged)
    shuffled = list(judged)
    shuffle.shuffle(shuffled)

    assert latest_by_identity(shuffled) == latest
    assert set(latest) == {("key", asset, ("id",)) for asset, _ in entries}
    for subject, chosen in latest.items():
        assert chosen.decided_at == max(v.decided_at for v, c in judged if identity(c) == subject)


def _key(asset: str, columns: tuple[str, ...], confidence: float) -> ScoredKey:
    score = Score(confidence=confidence, features={"n": 1.0}, contributions={"n": confidence})
    return ScoredKey(key=KeyCandidate(asset=asset, columns=columns), score=score)


def _link(
    dependent: tuple[str, ...], columns: tuple[str, ...], referenced: str, confidence: float
) -> ScoredRelationship:
    candidate = InclusionCandidate(
        dependent_asset="s.c",
        dependent_columns=dependent,
        referenced_asset=referenced,
        referenced_columns=columns,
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
        _link(("a_id",), ("id",), "s.a", confidences[3]),
        _link(("a_id",), ("id",), "s.b", confidences[4]),
        _link(("b_id",), ("id",), "s.b", confidences[5]),
    ]
    return keys, links


def _judged(
    candidates: Sequence[ScoredKey | ScoredRelationship],
    decision: api.Decision = "reject",
    minutes: int = 0,
) -> list[tuple[api.Verdict, api.Claim]]:
    """A Verdict on a stored claim with each candidate's names, as an earlier run made it."""
    pairs: list[tuple[api.Verdict, api.Claim]] = []
    for candidate in candidates:
        claim: api.Claim
        if isinstance(candidate, ScoredKey):
            claim = api.InferredKey(
                id=uuid4(),
                asset=candidate.key.asset,
                columns=candidate.key.columns,
                confidence=0.9,
                matches_declared=False,
                evidence=Evidence(),
            )
        else:
            c = candidate.containment.candidate
            claim = api.InferredRelationship(
                id=uuid4(),
                dependent_asset=c.dependent_asset,
                dependent_columns=c.dependent_columns,
                referenced_asset=c.referenced_asset,
                referenced_columns=c.referenced_columns,
                confidence=0.9,
                matches_declared=False,
                evidence=Evidence(),
            )
        verdict = _verdict(claim.subject_key, minutes, decision)
        pairs.append((verdict.model_copy(update={"claim_id": claim.id}), claim))
    return pairs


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
    judged = _judged([everything[i] for i in picked])

    kept_keys, on_keys = suppress_rejected(keys, judged, threshold)
    kept_links, on_links = suppress_rejected(links, judged, threshold)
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
    (on_key, _), (on_link, _) = judged = _judged([keys[0], links[1]])
    kept_keys, on_keys = suppress_rejected(keys, judged, 0.5)
    kept_links, on_links = suppress_rejected(links, judged, 0.5)

    assert (on_key.subject_key, on_link.subject_key) == (
        "key:s.a(id)",
        "relationship:s.c(a_id)->s.b(id)",
    )
    assert (on_keys, on_links) == ([on_key.id], [on_link.id])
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
    judged = [
        *_judged([keys[0]], "reject", 0),
        *_judged([keys[0]], "accept", 1),  # a later accept undoes the reject
        *_judged([keys[2]], "accept"),
        *_judged([links[2]], "reject"),
    ]

    assert suppress_rejected(keys, judged, 0.5) == (keys, [])
    # Already below the threshold: nothing to lower, so the Verdict did not shape the run.
    assert suppress_rejected(links, judged, 0.5) == (links, [])


def test_a_reject_counts_only_for_the_names_it_was_made_on() -> None:
    """A column named "a, b" and the Key (a, b) share a `subject_key`, because names are joined
    unescaped; a reject on one must not lower the other. Likewise for Relationships."""
    single = _key("s.t", ("a, b",), 0.9)
    composite = _key("s.t", ("a", "b"), 0.8)
    one_link = _link(("x, y",), ("a, b",), "s.t", 0.9)
    two_links = _link(("x", "y"), ("a", "b"), "s.t", 0.8)
    assert candidate_subject(single) == candidate_subject(composite)
    assert candidate_subject(one_link) == candidate_subject(two_links)

    judged = _judged([composite, two_links])
    kept_keys, on_keys = suppress_rejected([single, composite], judged, 0.5)
    kept_links, on_links = suppress_rejected([one_link, two_links], judged, 0.5)

    assert (kept_keys[0], kept_links[0]) == (single, one_link)
    assert kept_keys[1].score.original_confidence == kept_links[1].score.original_confidence == 0.8
    assert (on_keys, on_links) == ([judged[0][0].id], [judged[1][0].id])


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
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapters, source, first = analyzed
    link = next(c for c in api.get_claims(adapters, first.id) if c.kind == "relationship")
    rejected = api.record_verdict(adapters, link.id, "reject", decided_by="ana", note="coincidence")

    assert (rejected.run_id, rejected.subject_key) == (first.id, link.subject_key)
    assert api.build_report(adapters, first.id).verdicts == {link.id: rejected}
    caplog.set_level(logging.INFO)
    second = api.analyze(adapters, source, None, trace_id="b" * 32)
    assert link.subject_key not in _subjects(adapters, second)
    assert second.config.verdict_ids == (rejected.id,)
    (completed,) = [r for r in caplog.records if getattr(r, "event", None) == "run.completed"]
    assert getattr(completed, "verdicts_applied", None) == 1
    report = api.build_report(adapters, second.id)
    assert report.run.config.verdict_ids == (rejected.id,)
    # Who rejected it and when, for the run facts; the note stays on the judged claim.
    (applied,) = report.applied_verdicts.items()
    assert applied[0] == rejected.id
    assert applied[1].model_dump() == {"decided_by": "ana", "decided_at": rejected.decided_at}
    assert api.build_report(adapters, first.id).applied_verdicts == {}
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

    assert repository.for_source(UUID(int=1)) == [mine]
    assert repository.for_source(UUID(int=3)) == []


def test_errors_never_quote_a_note() -> None:
    """The CLI logs a failed command's error: it must not carry the note."""
    long_note = _verdict("key:a(x)", 0).model_dump() | {"note": "secret " * 300}
    with pytest.raises(ValueError, match="2000") as error:
        api.Verdict.model_validate(long_note)
    assert "secret" not in str(error.value)
    adapters = api.connect("postgresql+psycopg://u@127.0.0.1:1/none")
    assert adapters.verdicts._engine.hide_parameters  # type: ignore[attr-defined]


def test_a_reject_in_one_source_never_suppresses_a_claim_in_another(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
) -> None:
    adapters, source, first = analyzed
    twin = api.add_source(adapters, name="shop-twin", url=source.url)  # the same SQLite file
    api.take_snapshot(adapters, twin, None)
    link = next(c for c in api.get_claims(adapters, first.id) if c.kind == "relationship")
    rejected = api.record_verdict(adapters, link.id, "reject", decided_by="ana")

    in_twin = api.analyze(adapters, twin, None, trace_id="b" * 32)
    assert in_twin.config.verdict_ids == ()
    assert link.subject_key in _subjects(adapters, in_twin)
    again = api.analyze(adapters, source, None, trace_id="c" * 32)
    assert again.config.verdict_ids == (rejected.id,)  # the reject is live in its own source


def test_the_report_shows_a_verdict_only_on_a_claim_with_the_same_names(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
) -> None:
    """A reject on the Key (a, b) must not show, note and all, on a Key on a column named
    "a, b", although both have the subject_key key:main.customer(a, b)."""
    adapters, source, first = analyzed

    def stored_run(*columns: tuple[str, ...]) -> tuple[api.AnalysisRun, list[api.InferredKey]]:
        run = first.model_copy(update={"id": uuid4()})
        keys = [
            api.InferredKey(
                id=uuid4(),
                asset="main.customer",
                columns=c,
                confidence=0.9,
                matches_declared=False,
                evidence=Evidence(),
            )
            for c in columns
        ]
        adapters.runs.add(run, [], keys, data_source_id=source.id)
        return run, keys

    _, (composite,) = stored_run(("a", "b"))
    rejected = api.record_verdict(adapters, composite.id, "reject", decided_by="ana", note="no")
    later, (single, same) = stored_run(("a, b",), ("a", "b"))
    assert single.subject_key == same.subject_key == composite.subject_key

    assert api.build_report(adapters, later.id).verdicts == {same.id: rejected}


def test_a_report_reads_the_verdicts_once_and_each_judged_claim_once(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapters, source, first = analyzed
    claims = api.get_claims(adapters, first.id)
    link = next(c for c in claims if c.kind == "relationship")
    key = next(c for c in claims if c.kind == "key")
    rejected = api.record_verdict(adapters, link.id, "reject", decided_by="ana")
    accepts = [api.record_verdict(adapters, key.id, "accept", decided_by="ana") for _ in "abc"]
    second = api.analyze(adapters, source, None, trace_id="b" * 32)

    source_reads: list[UUID] = []
    claim_reads: list[UUID] = []
    read_source, read_claim = adapters.verdicts.for_source, adapters.runs.claim

    def counted_source(data_source_id: UUID) -> list[api.Verdict]:
        source_reads.append(data_source_id)
        return read_source(data_source_id)

    def counted_claim(claim_id: UUID) -> StoredClaim | None:
        claim_reads.append(claim_id)
        return read_claim(claim_id)

    monkeypatch.setattr(adapters.verdicts, "for_source", counted_source)
    monkeypatch.setattr(adapters.runs, "claim", counted_claim)
    report = api.build_report(adapters, second.id)

    assert source_reads == [source.id]
    assert claim_reads == [key.id]  # three Verdicts on it, one read
    assert set(report.applied_verdicts) == {rejected.id}
    (again,) = [c for c in report.claims if c.subject_key == key.subject_key]
    assert report.verdicts[again.id] == max(accepts, key=lambda v: (v.decided_at, v.id.int))
