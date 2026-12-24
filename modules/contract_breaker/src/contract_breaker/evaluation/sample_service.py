"""The sample service ContractBreaker ships with: authors and books, with defects behind switches.

Ticket 308: about 9 operations over two related resources, state in memory and fresh for each
app, so POST and DELETE are safe to send. Its OpenAPI document is frozen in `sample_openapi.json`
and served as is, so a FastAPI upgrade cannot change the contract under test. Every defect is a
named switch, off by default; with none on, the service keeps its contract (the clean control).
"""

import contextvars
import json
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from starlette.types import ASGIApp

from contract_breaker.evaluation.manifest import load_manifest

SPEC_PATH = Path(__file__).with_name("sample_openapi.json")

# Each defect of ticket 308's manifest (`defects.json`): what it breaks, in one line.
DEFECTS: Mapping[str, str] = {d.id: d.injection for d in load_manifest().defects}


def _json_integer(value: object) -> object:
    """JSON Schema's integer: `368.0` is one, `false` and `"368"` are not."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


# Strict, so the clean service turns away `false` or `"1"` where the spec says integer.
Integer = Annotated[int, BeforeValidator(_json_integer)]


class AuthorIn(BaseModel):
    model_config = ConfigDict(strict=True)

    name: Annotated[str, Field(min_length=1, max_length=80)]


class Author(AuthorIn):
    id: int


class BookIn(BaseModel):
    model_config = ConfigDict(strict=True)

    title: Annotated[str, Field(min_length=1, max_length=100)]
    year: Annotated[Integer, Field(ge=0, le=2100)]
    author_id: Integer


class Book(BookIn):
    id: int


def frozen_openapi() -> dict[str, Any]:
    """The contract under test, as committed."""
    spec: dict[str, Any] = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    return spec


def create_app(defects: frozenset[str] = frozenset()) -> FastAPI:
    """A fresh service with the named defects on and empty state."""
    unknown = defects - DEFECTS.keys()
    if unknown:
        raise ValueError(f"unknown defects: {', '.join(sorted(unknown))}")
    app = FastAPI(title="ContractBreaker sample", version="1", openapi_url=None)
    authors: dict[int, Author] = {}
    books: dict[int, Book] = {}
    replaced: dict[int, dict[str, Any]] = {}  # each book's last PUT body
    deleted_books: set[int] = set()
    next_id = iter(range(1, 1_000_000_000))

    def on(name: str) -> bool:
        return name in defects

    @app.get("/openapi.json", include_in_schema=False)
    def openapi() -> dict[str, Any]:
        return frozen_openapi()

    @app.get("/authors", response_model=None)
    def list_authors() -> list[Author] | Response:
        listed = list(authors.values())
        if on("authors_list_creates_author"):
            visitor = Author(id=next(next_id), name="visitor")
            authors[visitor.id] = visitor
        if on("authors_list_text_plain"):
            text = json.dumps([author.model_dump() for author in listed])
            return Response(text, media_type="text/plain")
        return listed

    @app.post("/authors", status_code=201, response_model=None)
    def create_author(body: dict[str, Any]) -> Author | JSONResponse:
        author_in = _author_in(body, allow_empty_name=on("author_empty_name_accepted"))
        name = author_in.name
        if on("author_long_name_rejected") and len(name) > 40:
            raise HTTPException(422, "invalid author")
        if on("author_name_non_ascii_server_error") and not name.isascii():
            return JSONResponse({"detail": "internal error"}, status_code=500)
        if on("author_duplicate_name_conflict") and any(a.name == name for a in authors.values()):
            return JSONResponse({"detail": "name taken"}, status_code=409)
        author = Author.model_construct(id=next(next_id), name=name)
        if not on("author_created_not_fetchable"):
            authors[author.id] = author
        return author

    @app.get("/authors/{author_id}", response_model=None)
    def get_author(author_id: int) -> Author | JSONResponse:
        if on("author_get_wide_id_server_error") and not -(2**31) <= author_id < 2**31:
            return JSONResponse({"detail": "internal error"}, status_code=500)
        author = _found(authors, author_id)
        if on("author_without_name"):
            return JSONResponse({"id": author.id})
        return author

    @app.delete("/authors/{author_id}", status_code=204)
    def delete_author(author_id: int, x_admin: Annotated[str | None, Header()] = None) -> Response:
        if on("author_delete_unknown_bare_string") and author_id not in authors:
            return JSONResponse("not found", status_code=404)
        _found(authors, author_id)
        bypass = on("author_delete_admin_header_bypass") and x_admin == "1"
        if any(book.author_id == author_id for book in books.values()) and not bypass:
            raise HTTPException(409, "author has books")
        if not on("author_served_after_delete"):
            del authors[author_id]
        return Response(status_code=204)

    @app.get("/books", response_model=None)
    def list_books() -> list[Book] | JSONResponse:
        if on("books_list_empty_not_found") and not books:
            raise HTTPException(404, "no books")
        if on("books_list_null_title"):
            return JSONResponse([{**book.model_dump(), "title": None} for book in books.values()])
        return list(books.values())

    @app.post("/books", status_code=201, response_model=None)
    def create_book(body: dict[str, Any]) -> Book | JSONResponse:
        # Validated by hand so a defect can let a value the spec forbids through.
        book_in = _book_in(
            body,
            allow_negative_year=on("book_negative_year_accepted"),
            convert_types=on("book_wrong_type_converted"),
        )
        if book_in.author_id not in authors:
            if on("book_refused_but_stored"):
                leaked = Book.model_construct(id=next(next_id), **book_in.model_dump())
                books[leaked.id] = leaked
            raise HTTPException(404, "no such author")
        if on("book_title_server_error") and len(book_in.title) > 40:
            return JSONResponse({"detail": "internal error"}, status_code=500)
        if on("book_year_1999_server_error") and book_in.year == 1999:
            return JSONResponse({"detail": "internal error"}, status_code=500)
        title = book_in.title.lower() if on("book_title_lowercased") else book_in.title
        # Unvalidated, so a value let through by a defect is stored as sent.
        book = Book.model_construct(
            id=next(next_id), title=title, year=book_in.year, author_id=book_in.author_id
        )
        books[book.id] = book
        return book

    @app.get("/books/{book_id}", response_model=None)
    def get_book(book_id: int) -> Book | JSONResponse:
        book = _found(books, book_id)
        if on("book_year_as_string"):
            return JSONResponse({**book.model_dump(), "year": str(book.year)})
        return book

    @app.put("/books/{book_id}", response_model=None)
    def replace_book(book_id: int, body: BookIn) -> Book | JSONResponse:
        if not (on("book_put_revives_deleted") and book_id in deleted_books):
            _found(books, book_id)
        if body.author_id not in authors:
            if on("book_put_unknown_author_server_error"):
                return JSONResponse({"detail": "internal error"}, status_code=500)
            raise HTTPException(404, "no such author")
        year = body.year
        if on("book_put_not_idempotent") and replaced.get(book_id) == body.model_dump():
            year = body.year + 1 if body.year < 2100 else body.year - 1
        replaced[book_id] = body.model_dump()
        book = Book(id=book_id, title=body.title, year=year, author_id=body.author_id)
        books[book_id] = book
        return book

    @app.delete("/books/{book_id}", status_code=204)
    def delete_book(book_id: int) -> Response:
        if on("book_delete_repeated_removes_another") and book_id not in books and books:
            del books[min(books)]
        _found(books, book_id)
        if not on("book_served_after_delete"):
            del books[book_id]
            deleted_books.add(book_id)
        if on("book_delete_undocumented_status"):
            return Response(status_code=200)
        return Response(status_code=204)

    return app


def _found[T](items: dict[int, T], item_id: int) -> T:
    if item_id not in items:
        raise HTTPException(404, "not found")
    return items[item_id]


def _author_in(body: dict[str, Any], *, allow_empty_name: bool) -> AuthorIn:
    if allow_empty_name and body.get("name") == "":
        return AuthorIn.model_construct(name="")
    try:
        return AuthorIn.model_validate(body)
    except ValueError as error:
        raise HTTPException(422, "invalid author") from error


def _book_in(body: dict[str, Any], *, allow_negative_year: bool, convert_types: bool) -> BookIn:
    """The book, validated against the spec except where a defect lets a value through."""
    let_through: dict[str, Any] = {}
    year = body.get("year")
    if allow_negative_year and isinstance(year, int) and not isinstance(year, bool) and year < 0:
        let_through["year"] = year
    try:
        checked = BookIn.model_validate(
            {**body, **dict.fromkeys(let_through, 0)}, strict=not convert_types
        )
    except ValueError as error:
        raise HTTPException(422, "invalid book") from error
    return checked.model_copy(update=let_through)


@contextmanager
def serve(app: ASGIApp) -> Iterator[str]:
    """Serve `app` on 127.0.0.1 on a free port for the block; yields its base URL."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    # In a copy of this context, so its log lines carry the caller's trace ID (rule 5).
    thread = threading.Thread(
        target=contextvars.copy_context().run, args=(server.run,), daemon=True
    )
    thread.start()
    deadline = time.monotonic() + 30  # slow when many run at once, as in `contract eval`
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            why = "stopped" if not thread.is_alive() else "took over 30 s"
            raise RuntimeError(f"The sample service did not start: it {why}.")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
