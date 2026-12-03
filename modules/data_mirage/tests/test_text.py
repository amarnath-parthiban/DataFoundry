"""Text classes and built-in text for random text columns (issue #61)."""

import os
import re
from collections.abc import Mapping

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from data_mirage import api
from data_mirage.domain.generation import Generated, generate
from data_mirage.domain.model import Blueprint, GenerationConfig, SourceTable, TextKind
from data_mirage.domain.privacy import _wilson_upper
from data_mirage.domain.text import PATTERNS, classify, generate_text
from data_mirage.evaluation import harness

EMAILS = [f"user{i}@shop.org" for i in range(40)]
PHONES = [f"(503) 555-{i:04d}" for i in range(30)] + [f"+44 20 7946 {i:04d}" for i in range(10)]
STRICT_EMAIL = re.compile(r"[a-z]+\.[a-z]+\d{1,3}@example\.com")
STRICT_PHONE = re.compile(r"\(\d{3}\) \d{3}-\d{4}|\+\d{2} \d{2} \d{4} \d{4}")


def _made(values: list[str], n: int = 500, seed: int = 0) -> tuple[TextKind, list[str]]:
    text = classify(values)
    return text.kind, generate_text(text, values, n, 5, np.random.default_rng(seed))


def test_class_and_its_evidence() -> None:
    assert classify(EMAILS).kind == "email"
    assert classify(EMAILS).shares == {"email": 1.0}
    mixed = classify(EMAILS[:7] + ["n/a"] * 3)
    assert (mixed.kind, mixed.shares) == ("free_text", {"email": 0.7})
    assert classify(["Maria Anders", "Ana Trujillo"]).kind == "person_name"
    assert classify(["98052", "V9B 2C3", "SW8 4BG"]).kind == "postal_code"
    assert classify(["https://a.example/x", "www.b.org/y"]).kind == "url"


def test_emails_and_phones_validate_and_copy_nothing() -> None:
    kind, emails = _made(EMAILS)
    assert kind == "email"
    assert all(STRICT_EMAIL.fullmatch(e) for e in emails)
    assert set(emails).isdisjoint(EMAILS)
    kind, phones = _made(PHONES)
    assert kind == "phone"
    assert all(STRICT_PHONE.fullmatch(p) for p in phones)
    assert set(phones).isdisjoint(PHONES)


def test_only_common_shapes_are_kept() -> None:
    _, phones = _made(
        [f"555-{i:04d}" for i in range(4)] + [f"555 0{i}0 {i}{i}{i}" for i in range(9)]
    )
    assert {re.sub(r"\d", "9", p) for p in phones} == {"999 999 999"}
    _, rare = _made(["555-0100", "555 0100 1", "(555) 0100", "+1 5550100"])
    assert {re.sub(r"\d", "9", p) for p in rare} == {"999-999-9999"}


@settings(max_examples=60, deadline=None)
@given(
    values=st.lists(
        st.one_of(
            st.sampled_from(EMAILS + PHONES + ["Maria Anders", "12209", "https://x.org/a"]),
            st.text(max_size=40),
        ),
        min_size=1,
        max_size=30,
    ),
    seed=st.integers(0, 2**32),
)
def test_values_match_their_class(values: list[str], seed: int) -> None:
    kind, made = _made(values, n=50, seed=seed)
    assert len(made) == 50
    if kind == "free_text":
        lengths = [len(v) for v in values]
        assert all(min(lengths) <= len(v) <= max(lengths) for v in made)
    else:
        assert all(PATTERNS[kind].fullmatch(v) for v in made)


@pytest.mark.benchmark
@pytest.mark.parametrize("name", ["chinook", "tpch", "northwind", "pagila", "adventureworks"])
def test_benchmark_text_is_copied_no_more_than_by_chance(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Per random text column, the share of generated values equal to a fitted value stays
    within the 95% Wilson upper bound of the natural share: held-out values equal to one."""
    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if name not in {"chinook", "tpch"} and not server_url:
        pytest.skip("DATAFOUNDRY_BENCHMARK_DATABASE_URL is not set.")
    runs: list[tuple[Mapping[str, SourceTable], Generated]] = []

    def spy(
        blueprint: Blueprint, source: Mapping[str, SourceTable], config: GenerationConfig
    ) -> Generated:
        runs.append((source, made := generate(blueprint, source, config)))
        return made

    monkeypatch.setattr(harness, "generate", spy)
    api.evaluate_benchmarks([name], seeds=[0], trace_id="c" * 32, server_url=server_url)
    ((source, made),) = runs
    checked = 0
    for summary, table in zip(made.summaries, made.tables, strict=True):
        real = source[summary.name]
        fitted = set(made.fitted[summary.name])
        for column in summary.text_classes:
            values = real.columns[column]
            seen = {str(values[i]) for i in fitted if values[i] is not None}
            held = [str(v) for i, v in enumerate(values) if i not in fitted and v is not None]
            fake = [v for v in table.columns[column] if v is not None]
            natural = sum(v in seen for v in held) / len(held) if held else 0.0
            rate = sum(v in seen for v in fake) / len(fake) if fake else 0.0
            assert rate <= _wilson_upper(natural, len(held)), f"{summary.name}.{column}"
            checked += 1
    assert checked
