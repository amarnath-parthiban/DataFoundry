"""Ticket 308's defect catalogue: each switch changes what its scenario observes, and only when
on. Whether Schemathesis or ContractBreaker finds it is the benchmark's question, not this one."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from contract_breaker.evaluation.manifest import load_manifest
from contract_breaker.evaluation.sample_service import DEFECTS, create_app

Scenario = Callable[[TestClient], Any]


def _author(c: TestClient, name: str = "Ann") -> int:
    found: int = c.post("/authors", json={"name": name}).json()["id"]
    return found


def _book(c: TestClient, author_id: int, title: str = "Dune", year: int = 1965) -> int:
    found: int = c.post(
        "/books", json={"title": title, "year": year, "author_id": author_id}
    ).json()["id"]
    return found


def _post_book(c: TestClient, **fields: Any) -> Any:
    return c.post("/books", json={"title": "Dune", "year": 1965, "author_id": _author(c)} | fields)


def _put_twice(c: TestClient) -> Any:
    author = _author(c)
    book = _book(c, author)
    body = {"title": "Dune", "year": 1965, "author_id": author}
    c.put(f"/books/{book}", json=body)
    return c.put(f"/books/{book}", json=body).json()


def _delete_twice(c: TestClient) -> int:
    author = _author(c)
    first = _book(c, author)
    _book(c, author, title="Emma")
    c.delete(f"/books/{first}")
    c.delete(f"/books/{first}")
    return len(c.get("/books").json())


def _get_after_delete(c: TestClient, path: str) -> int:
    c.delete(path)
    return c.get(path).status_code


def _put_after_delete(c: TestClient) -> list[int]:
    author = _author(c)
    path = f"/books/{_book(c, author)}"
    c.delete(path)
    put = c.put(path, json={"title": "Dune", "year": 1965, "author_id": author})
    return [put.status_code, c.get(path).status_code]


SCENARIOS: dict[str, Scenario] = {
    "book_title_server_error": lambda c: _post_book(c, title="x" * 41).status_code,
    "author_name_non_ascii_server_error": lambda c: (
        c.post("/authors", json={"name": "Zoë"}).status_code
    ),
    "book_put_unknown_author_server_error": lambda c: (
        c.put(
            f"/books/{_book(c, _author(c))}", json={"title": "D", "year": 1, "author_id": 999}
        ).status_code
    ),
    "author_without_name": lambda c: c.get(f"/authors/{_author(c)}").json(),
    "book_year_as_string": lambda c: c.get(f"/books/{_book(c, _author(c))}").json(),
    "books_list_null_title": lambda c: [_book(c, _author(c)), c.get("/books").json()],
    "book_delete_undocumented_status": lambda c: (
        c.delete(f"/books/{_book(c, _author(c))}").status_code
    ),
    "author_duplicate_name_conflict": lambda c: [
        _author(c),
        c.post("/authors", json={"name": "Ann"}).status_code,
    ],
    "authors_list_text_plain": lambda c: c.get("/authors").headers["content-type"],
    "book_negative_year_accepted": lambda c: _post_book(c, year=-1).status_code,
    "author_empty_name_accepted": lambda c: c.post("/authors", json={"name": ""}).status_code,
    "author_long_name_rejected": lambda c: c.post("/authors", json={"name": "x" * 41}).status_code,
    "book_served_after_delete": lambda c: _get_after_delete(c, f"/books/{_book(c, _author(c))}"),
    "author_created_not_fetchable": lambda c: c.get(f"/authors/{_author(c)}").status_code,
    "author_served_after_delete": lambda c: _get_after_delete(c, f"/authors/{_author(c)}"),
    "authors_list_creates_author": lambda c: [c.get("/authors").json(), c.get("/authors").json()],
    "book_put_not_idempotent": _put_twice,
    "book_delete_repeated_removes_another": _delete_twice,
    "author_get_wide_id_server_error": lambda c: c.get(f"/authors/{2**31}").status_code,
    "author_delete_unknown_bare_string": lambda c: c.delete("/authors/999").json(),
    "books_list_empty_not_found": lambda c: c.get("/books").status_code,
    "book_wrong_type_converted": lambda c: _post_book(c, year="1965").status_code,
    "book_put_revives_deleted": _put_after_delete,
    "book_refused_but_stored": lambda c: [
        _post_book(c, author_id=999).status_code,
        c.get("/books").json(),
    ],
    "book_title_lowercased": lambda c: _post_book(c).json()["title"],
    "book_year_1999_server_error": lambda c: _post_book(c, year=1999).status_code,
    "author_delete_admin_header_bypass": lambda c: (
        c.delete(
            f"/authors/{c.get(f'/books/{_book(c, _author(c))}').json()['author_id']}",
            headers={"X-Admin": "1"},
        ).status_code
    ),
}


def test_the_manifest_covers_ticket_308s_catalogue() -> None:
    manifest = load_manifest()
    by_split: dict[str, list[str]] = {}
    for defect in manifest.defects:
        by_split.setdefault(defect.split, []).append(defect.class_)
    own_classes = [
        "server_error",
        "response_schema",
        "undocumented_response",
        "input_validation",
        "stateful",
        "own_check",
    ]
    assert sorted(by_split["development"]) == sorted(own_classes * 3)
    assert sorted(by_split["holdout"]) == sorted(own_classes)
    assert len(by_split["known_miss"]) == 3
    assert all(defect.source in manifest.sources for defect in manifest.defects)
    assert len(DEFECTS) == len(manifest.defects)  # ids are unique
    assert SCENARIOS.keys() == DEFECTS.keys()


@pytest.mark.parametrize("defect", sorted(DEFECTS))
def test_each_switch_changes_its_scenario_only_when_on(defect: str) -> None:
    scenario = SCENARIOS[defect]
    clean = scenario(TestClient(create_app()))
    defective = scenario(TestClient(create_app(frozenset({defect}))))

    assert defective != clean


def test_an_unknown_defect_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown defects"):
        create_app(frozenset({"no_such_defect"}))
