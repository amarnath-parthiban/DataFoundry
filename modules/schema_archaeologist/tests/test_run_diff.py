"""Run diff (issue #50): two runs' claims matched by subject, with the Verdicts that count."""

import re
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist import api
from schema_archaeologist.domain.claims import ClaimDiff, Evidence, diff_claims


def _key(asset: str, confidence: float) -> api.InferredKey:
    return api.InferredKey(
        id=uuid4(),
        asset=asset,
        columns=("id",),
        confidence=confidence,
        matches_declared=False,
        evidence=Evidence(),
    )


confidences = st.dictionaries(st.sampled_from("abcdef"), st.floats(0, 1))


@given(confidences, confidences, st.floats(0, 1))
def test_every_subject_lands_in_exactly_one_group(
    old: dict[str, float], new: dict[str, float], threshold: float
) -> None:
    before = [_key(a, c) for a, c in old.items()]
    diff = diff_claims(before, [_key(a, c) for a, c in new.items()], threshold)

    assert {c.subject_key for c in diff.added} == {f"key:{a}(id)" for a in new.keys() - old.keys()}
    assert {c.subject_key for c in diff.removed} == {
        f"key:{a}(id)" for a in old.keys() - new.keys()
    }
    assert all(abs(c.new.confidence - c.old.confidence) > threshold for c in diff.changed)
    assert len(diff.changed) + diff.unchanged == len(old.keys() & new.keys())
    assert diff_claims(before, before, threshold) == ClaimDiff(unchanged=len(before))


def _pagila(reports: Path, version: str) -> api.RunReport:
    """Stripped Pagila scored by that release's Pagila fold model, from its release report."""
    html = (reports / f"v{version}" / "pagila-clean" / "run.html").read_text(encoding="utf-8")
    data = re.search(r'<script type="application/json" id="run-data">(.*?)</script>', html, re.S)
    assert data
    return api.RunReport.model_validate_json(data.group(1))


def _snapshot(snapshot_id: UUID, source: api.DataSource, taken_at: datetime) -> api.SchemaSnapshot:
    return api.SchemaSnapshot(
        id=snapshot_id,
        data_source_id=source.id,
        taken_at=taken_at,
        content_hash="0",
        structure=api.SnapshotStructure(assets=()),
    )


@pytest.fixture
def pagila(repo_root: Path) -> tuple[api.Adapters, api.RunReport, api.RunReport]:
    """The 0.1.0 and 0.2.0 Pagila runs stored as two runs of one source."""
    adapters = api.in_memory()
    source = api.add_source(adapters, name="pagila", url="sqlite:///pagila.db")
    reports = repo_root / "reports"
    old, new = _pagila(reports, "0.1.0"), _pagila(reports, "0.2.0")
    for report in (old, new):
        adapters.snapshots.add(_snapshot(report.run.snapshot_id, source, report.run.started_at))
        adapters.runs.add(report.run, report.profiles, report.claims, source.id)
    return adapters, old, new


def test_pagila_from_0_1_0_to_0_2_0_shows_the_recall_change_and_verdicts(
    pagila: tuple[api.Adapters, api.RunReport, api.RunReport], tmp_path: Path
) -> None:
    adapters, old, new = pagila
    subject = "relationship:public.address(city_id)->public.city(city_id)"
    link = next(c for c in old.claims if c.subject_key == subject)
    verdict = api.record_verdict(
        adapters, link.id, "accept", decided_by="ana", note="city of an <address>"
    )

    diff = api.diff_runs(adapters, old.run.id, new.run.id)

    assert (diff.old_run.config.model.version, diff.new_run.config.model.version) == (
        "0.1.0-without-pagila",
        "0.2.0-without-pagila",
    )
    # 0.1.0 found 15 of Pagila's 18 Relationships; 0.2.0 finds the other 3 and loses none.
    assert [c.subject_key for c in diff.claims.added if c.kind == "relationship"] == [
        "relationship:public.customer(address_id)->public.address(address_id)",
        "relationship:public.film_category(film_id)->public.film(film_id)",
        "relationship:public.staff(store_id)->public.store(store_id)",
    ]
    assert not [c for c in diff.claims.removed if c.kind == "relationship"]
    changed = next(c for c in diff.claims.changed if c.old.id == link.id)
    assert diff.verdicts[changed.new.id] == verdict

    json_path, html_path = api.write_diff(diff, tmp_path)
    assert api.RunDiff.model_validate_json(json_path.read_text(encoding="utf-8")) == diff
    page = html_path.read_text(encoding="utf-8")
    assert "Accepted by ana" in page
    assert "city of an &lt;address&gt;" in page
    assert "<address>" not in page
    assert "0.1.0-without-pagila" in page
    assert "public.staff (store_id) -&gt; public.store (store_id)" in page


def test_diff_refuses_runs_of_two_sources_and_failed_runs(
    pagila: tuple[api.Adapters, api.RunReport, api.RunReport],
) -> None:
    adapters, old, new = pagila
    other = api.add_source(adapters, name="other", url="sqlite:///other.db")
    elsewhere = new.run.model_copy(update={"id": uuid4(), "snapshot_id": uuid4()})
    adapters.snapshots.add(_snapshot(elsewhere.snapshot_id, other, elsewhere.started_at))
    adapters.runs.add(elsewhere, [])
    failed = new.run.model_copy(update={"id": uuid4(), "status": "failed"})
    adapters.runs.add(failed, [])

    with pytest.raises(api.CatalogError, match="different sources"):
        api.diff_runs(adapters, old.run.id, elsewhere.id)
    with pytest.raises(api.CatalogError, match="failed"):
        api.diff_runs(adapters, old.run.id, failed.id)
