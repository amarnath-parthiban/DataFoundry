"""Undecided claims: which candidates become one, what a run stores of them, and that nothing but
an accept ever puts one to use."""

import json
import logging
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist import api
from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.claims import InferredKey, InferredRelationship
from schema_archaeologist.domain.features import KEY_FEATURES, RELATIONSHIP_FEATURES
from schema_archaeologist.domain.profiles import Containment, InclusionCandidate
from schema_archaeologist.domain.scoring import Score, ScoredKey, ScoredRelationship, score
from schema_archaeologist.domain.selection import select
from schema_archaeologist.domain.undecided import LACKING, PRESENT, undecided_claims
from schema_archaeologist.domain.verdicts import identity
from schema_archaeologist.evaluation import benchmarks
from schema_archaeologist.infrastructure.models import load_model
from schema_archaeologist.infrastructure.repositories import (
    InMemoryRunRepository,
    _claim_from_row,
    _claim_row,
    _run,
)

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"
MODEL, MODEL_SHA256 = load_model()
CONFIG = api.RunConfig(model=MODEL, model_sha256=MODEL_SHA256)
NOTHING = api.SnapshotStructure(assets=())


def _score(names: tuple[str, ...], confidence: float) -> Score:
    values = dict.fromkeys(names, 0.5)
    return Score(confidence=confidence, features=values, contributions=values)


def _key(asset: str, columns: tuple[str, ...], confidence: float) -> ScoredKey:
    return ScoredKey(
        key=KeyCandidate(asset=asset, columns=columns), score=_score(KEY_FEATURES, confidence)
    )


def _link(column: str, asset: str, confidence: float) -> ScoredRelationship:
    return ScoredRelationship(
        containment=Containment(
            candidate=InclusionCandidate(
                dependent_asset="s.child",
                dependent_columns=(column,),
                referenced_asset=asset,
                referenced_columns=("a",),
            ),
            dependent_distinct=10,
            missing_distinct=1,
        ),
        score=_score(RELATIONSHIP_FEATURES, confidence),
    )


def _undecided(
    keys: list[ScoredKey],
    links: list[ScoredRelationship],
    rejected: set[tuple[object, ...]] | None = None,
) -> tuple[list[InferredKey | InferredRelationship], int]:
    selection = select(
        keys, links, NOTHING, min_key_confidence=0.5, min_relationship_confidence=0.5
    )
    claims, counts = undecided_claims(keys, links, selection, NOTHING, CONFIG, rejected or set())
    assert counts.kept == len(claims)
    return claims, counts.below


_CONFIDENCE = st.sampled_from([0.0, 0.1, 0.19, 0.2, 0.35, 0.49, 0.5, 0.7, 1.0])
_KEY_COLUMNS = st.sampled_from([("a",), ("b",), ("a", "b"), ("b", "c")])


@given(
    keys=st.dictionaries(st.tuples(st.sampled_from(["s.p", "s.q"]), _KEY_COLUMNS), _CONFIDENCE),
    links=st.dictionaries(
        st.tuples(st.sampled_from(["x", "y"]), st.sampled_from(["s.p", "s.q"])), _CONFIDENCE
    ),
)
def test_undecided_is_every_near_miss_whose_columns_have_no_winner(
    keys: dict[tuple[str, tuple[str, ...]], float], links: dict[tuple[str, str], float]
) -> None:
    scored_keys = [_key(*subject, confidence) for subject, confidence in keys.items()]
    scored_links = [_link(*subject, confidence) for subject, confidence in links.items()]
    selection = select(
        scored_keys, scored_links, NOTHING, min_key_confidence=0.5, min_relationship_confidence=0.5
    )
    claims, below = _undecided(scored_keys, scored_links)

    won = {r.dependent_columns for r in selection.relationships}
    near_links = {(c, a) for (c, a), v in links.items() if 0.2 <= v < 0.5 and (c,) not in won}
    near_keys = {
        (asset, columns)
        for (asset, columns), confidence in keys.items()
        if 0.2 <= confidence < 0.5
        and not any(
            k.asset == asset and (set(k.columns) < set(columns) or set(k.columns) > set(columns))
            for k in selection.keys
        )
    }
    assert {(c.asset, c.columns) for c in claims if isinstance(c, InferredKey)} == near_keys
    assert {
        (c.dependent_columns[0], c.referenced_asset)
        for c in claims
        if isinstance(c, InferredRelationship)
    } == near_links
    assert below == sum(v < 0.2 for v in (*keys.values(), *links.values()))
    assert all(c.tier == "undecided" and c.reason and c.evidence.features for c in claims)
    assert {k.tier for k in selection.keys} <= {"selected"}
    assert {r.tier for r in selection.relationships} <= {"selected"}


def test_a_rejected_candidate_is_not_undecided_and_takes_its_relationships_with_it() -> None:
    keys = [_key("s.p", ("a",), 0.4), _key("s.q", ("a",), 0.9)]
    links = [_link("x", "s.p", 0.4), _link("y", "s.q", 0.3), _link("z", "s.q", 0.3)]
    rejected = {identity(keys[0]), identity(links[1])}
    claims, _ = _undecided(keys, links, rejected)
    assert [c.describe() for c in claims] == ["s.child (z) -> s.q (a)"]


def test_the_other_candidates_are_in_the_evidence_and_only_lower_ones_lost() -> None:
    claims, _ = _undecided([], [_link("x", "s.p", 0.4), _link("x", "s.q", 0.3)])
    first, second = claims
    assert [r.subject for r in first.evidence.rivals] == ["s.child (x) -> s.q (a)"]
    assert [r.confidence for r in second.evidence.rivals] == [0.4]
    assert second.evidence.rivals[0].lost_on is None


def _reason(**features: float) -> str:
    """The reason given to a Relationship to a selected Key whose features are all at their
    best, apart from `features`."""
    best = {n: float(n not in PRESENT) for n in RELATIONSHIP_FEATURES} | features
    link = _link("x", "s.p", 0.0)
    scored = score(MODEL.relationships, best).model_copy(update={"confidence": 0.4})
    claims, _ = _undecided([_key("s.p", ("a",), 0.9)], [link.model_copy(update={"score": scored})])
    (claim,) = claims
    assert claim.reason is not None
    return claim.reason


def test_the_reason_is_plain_and_names_what_held_the_candidate_back() -> None:
    needed = "It scored 0.40, and a Relationship needs 0.50 to be selected."
    assert _reason() == needed
    assert _reason(name_similarity=0.2, containment=0.9) == (
        f"{needed} What held it back most: the column names differ."
    )
    # The name feature is 0 whenever a smaller table fits as well, so it must not be blamed.
    assert _reason(most_specific=0.0, names_referenced_table=0.0) == (
        f"{needed} What held it back most: a smaller table holds its values at least as well."
    )
    (claim,), _ = _undecided([], [_link("x", "s.p", 0.4)])
    assert claim.reason is not None
    assert claim.reason.endswith("The columns it references are not a selected Key either.")
    # One column is no reason against a Key.
    (single,), _ = _undecided([_key("s.p", ("a",), 0.4)], [])
    assert "more than one column" not in (single.reason or "")


def test_every_phrase_belongs_to_a_feature_and_to_one_side() -> None:
    assert LACKING.keys() | PRESENT.keys() <= {*KEY_FEATURES, *RELATIONSHIP_FEATURES}
    assert not LACKING.keys() & PRESENT.keys()


@pytest.fixture
def analyzed(
    school: tuple[benchmarks.Benchmark, Path],
) -> tuple[api.Adapters, api.DataSource, api.AnalysisRun]:
    adapters = api.in_memory()
    source = api.add_source(adapters, name="school", url=f"sqlite:///{school[1].as_posix()}")
    api.take_snapshot(adapters, source, None)
    return adapters, source, api.analyze(adapters, source, None, trace_id="a" * 32)


Analyzed = tuple[api.Adapters, api.DataSource, api.AnalysisRun]


def _link_of(report: api.RunReport) -> InferredRelationship:
    (found,) = [c for c in report.undecided if isinstance(c, InferredRelationship)]
    return found


def test_a_run_keeps_its_undecided_claims_apart_from_the_selected_ones(
    analyzed: Analyzed, caplog: pytest.LogCaptureFixture
) -> None:
    adapters, source, run = analyzed
    report = api.build_report(adapters, run.id)
    assert [c.describe() for c in report.undecided] == [
        "main.enrolment (student_id, grade)",
        "main.course (course_id) -> main.student (student_id)",
    ]
    for claim in report.undecided:
        assert claim.reason
        assert claim.evidence.contributions
        stored = adapters.runs.claim(claim.id)
        assert stored is not None
        assert stored.claim == claim
    assert run.metadata.undecided is not None
    assert run.metadata.undecided.kept == 2
    assert run.metadata.undecided_line().startswith("Undecided claims: 2, ")

    selected = api.get_claims(adapters, run.id)
    assert report.claims == selected
    assert all(c.tier == "selected" for c in selected)
    caplog.set_level(logging.INFO)
    api.analyze(adapters, source, None, trace_id="b" * 32)
    (done,) = [r for r in caplog.records if getattr(r, "event", None) == "run.completed"]
    assert vars(done)["undecided_count"] == 2
    assert vars(done)["relationship_count"] == sum(c.kind == "relationship" for c in selected)


def test_an_accept_puts_an_undecided_claim_in_the_graph_and_nowhere_else(
    analyzed: Analyzed,
) -> None:
    adapters, source, first = analyzed

    def standing(run: api.AnalysisRun) -> tuple[str | None, str, str | None]:
        claim = _link_of(api.build_report(adapters, run.id))
        graph = api.schema_graph(adapters, run.id)
        (item,) = [r for r in graph.relationships if r.claim_id == claim.id]
        return item.tier, item.decision, item.use

    def used(run: api.AnalysisRun) -> tuple[set[str], str, int]:
        """What selection, export and a diff make of the run, by names."""
        exported = api.export_run(adapters, run.id, min_confidence=0.0)
        diff = api.diff_runs(adapters, first.id, run.id)
        claims = {c.subject_key for c in api.get_claims(adapters, run.id)}
        return claims, api.render(exported, api.ExportFormat.SQL), len(diff.claims.added)

    before = used(first)
    claim = _link_of(api.build_report(adapters, first.id))
    assert standing(first) == ("undecided", "none", None)

    accepted = api.record_verdict(adapters, claim.id, "accept", decided_by="ana")
    assert (accepted.run_id, accepted.subject_key) == (first.id, claim.subject_key)
    assert standing(first) == ("undecided", "accepted", "accepted")
    assert api.build_report(adapters, first.id).verdicts == {claim.id: accepted}
    # It stays undecided in later runs, with the accept: the model never sees a Verdict.
    second = api.analyze(adapters, source, None, trace_id="b" * 32)
    assert standing(second) == ("undecided", "accepted", "accepted")
    assert used(first) == used(second) == before

    api.record_verdict(adapters, claim.id, "reject", decided_by="ana")
    assert standing(second) == ("undecided", "rejected", None)
    third = api.analyze(adapters, source, None, trace_id="c" * 32)
    report = api.build_report(adapters, third.id)
    assert [c.kind for c in report.undecided] == ["key"]  # decided, so not asked again
    assert third.config.verdict_ids == ()  # and nothing was lowered to do it
    assert used(third) == before


def test_a_run_stored_before_undecided_claims_were_kept_still_loads(analyzed: Analyzed) -> None:
    _, source, run = analyzed
    claims = [c for c in api.get_claims(analyzed[0], run.id) if c.kind in ("key", "relationship")]
    old = []
    for claim in claims:
        # The row as PostgreSQL returns it, without the fields.
        row = _claim_row(claim, run.id, source.id)
        assert row["subject"].pop("tier") == "selected"
        assert row["subject"].pop("reason") is None
        old.append(_claim_from_row(row))
    assert old == claims

    values = run.model_dump(exclude={"config", "metadata"})
    values["config"] = run.config.model_dump(mode="json")
    values["run_metadata"] = run.metadata.model_dump(mode="json")
    assert values["run_metadata"].pop("undecided") is not None
    older = _run(values)
    assert older.metadata.undecided is None
    assert older.metadata.undecided_line() == "Undecided claims: not recorded for this run."
    runs = InMemoryRunRepository()
    runs.add(older, [], old, source.id)
    assert len(runs.claims(run.id)) == len(claims)
    assert runs.claims(run.id, "undecided") == []


def test_the_report_lists_them_in_their_own_section(analyzed: Analyzed, tmp_path: Path) -> None:
    adapters, _, run = analyzed
    report = api.build_report(adapters, run.id)
    document = json.loads(api.write_json_report(report, tmp_path).read_text("utf-8"))
    shown = {c["id"] for c in document["undecided"]}
    assert shown == {str(c.id) for c in report.undecided}
    assert not shown & {c["id"] for c in document["claims"]}
    page = api.write_html_report(report, tmp_path).read_text("utf-8")
    assert '<table id="undecided"' in page
    assert f'<p id="undecided-count" class="meta">{run.metadata.undecided_line()}</p>' in page
    # The page of a run from before then still draws.
    assert api.RunReport.model_validate(
        {k: v for k, v in document.items() if k != "undecided"}
    ) == report.model_copy(update={"undecided": []})


@pytest.mark.postgres
def test_postgresql_stores_both_tiers_and_takes_a_verdict_on_an_undecided_claim(
    postgres_url: str, school: tuple[benchmarks.Benchmark, Path]
) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    adapters = api.connect(postgres_url)
    source = api.add_source(
        adapters, name="undecided-claims", url=f"sqlite:///{school[1].as_posix()}"
    )
    api.take_snapshot(adapters, source, None)
    run = api.analyze(adapters, source, None, trace_id="a" * 32)
    report = api.build_report(adapters, run.id)
    assert len(report.undecided) == 2
    assert all(c.tier == "selected" for c in report.claims)
    claim = _link_of(report)
    api.record_verdict(adapters, claim.id, "accept", decided_by="ana")
    graph = api.schema_graph(adapters, run.id)
    (item,) = [r for r in graph.relationships if r.claim_id == claim.id]
    assert (item.tier, item.use) == ("undecided", "accepted")
