"""Verdicts: recorded against a claim, shown on later claims with the same subject."""

import random
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist import api
from schema_archaeologist.domain.verdicts import latest_by_subject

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


def test_a_verdict_shows_on_its_claim_and_on_a_later_run_without_changing_scores(
    analyzed: tuple[api.Adapters, api.DataSource, api.AnalysisRun],
) -> None:
    adapters, source, first = analyzed
    link = next(c for c in api.get_claims(adapters, first.id) if c.kind == "relationship")
    rejected = api.record_verdict(adapters, link.id, "reject", decided_by="ana", note="coincidence")
    accepted = api.record_verdict(adapters, link.id, "accept", decided_by="ana")

    assert (rejected.run_id, rejected.subject_key) == (first.id, link.subject_key)
    assert api.build_report(adapters, first.id).verdicts == {link.id: accepted}

    second = api.analyze(adapters, source, None, trace_id="b" * 32)
    report = api.build_report(adapters, second.id)
    (again,) = [c for c in report.claims if c.subject_key == link.subject_key]
    assert report.verdicts == {again.id: accepted}
    assert again.confidence == link.confidence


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
