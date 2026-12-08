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
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from starlette.types import ASGIApp

SPEC_PATH = Path(__file__).with_name("sample_openapi.json")

# Each defect: what it breaks, in one line. The versioned manifest of ticket 308 lists them with
# their class, operation and whether plain Schemathesis is expected to find them.
DEFECTS: Mapping[str, str] = {
    "book_title_server_error": "POST /books answers 500 to a title longer than 40 characters",
    "author_without_name": "GET /authors/{author_id} leaves out the required `name`",
    "book_delete_undocumented_status": "DELETE /books/{book_id} answers 200, documented as 204",
    "book_negative_year_accepted": "POST /books accepts a negative year the spec forbids",
}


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
    next_id = iter(range(1, 1_000_000_000))

    def on(name: str) -> bool:
        return name in defects

    @app.get("/openapi.json", include_in_schema=False)
    def openapi() -> dict[str, Any]:
        return frozen_openapi()

    @app.get("/authors")
    def list_authors() -> list[Author]:
        return list(authors.values())

    @app.post("/authors", status_code=201)
    def create_author(body: AuthorIn) -> Author:
        author = Author(id=next(next_id), name=body.name)
        authors[author.id] = author
        return author

    @app.get("/authors/{author_id}", response_model=None)
    def get_author(author_id: int) -> Author | JSONResponse:
        author = _found(authors, author_id)
        if on("author_without_name"):
            return JSONResponse({"id": author.id})
        return author

    @app.delete("/authors/{author_id}", status_code=204)
    def delete_author(author_id: int) -> Response:
        _found(authors, author_id)
        if any(book.author_id == author_id for book in books.values()):
            raise HTTPException(409, "author has books")
        del authors[author_id]
        return Response(status_code=204)

    @app.get("/books")
    def list_books() -> list[Book]:
        return list(books.values())

    @app.post("/books", status_code=201, response_model=None)
    def create_book(body: dict[str, Any]) -> Book | JSONResponse:
        # Validated by hand so a defect can let a value the spec forbids through.
        book_in = _book_in(body, allow_negative_year=on("book_negative_year_accepted"))
        if book_in.author_id not in authors:
            raise HTTPException(404, "no such author")
        if on("book_title_server_error") and len(book_in.title) > 40:
            return JSONResponse({"detail": "internal error"}, status_code=500)
        # Unvalidated, so a negative year let through by a defect is stored as sent.
        book = Book.model_construct(id=next(next_id), **book_in.model_dump())
        books[book.id] = book
        return book

    @app.get("/books/{book_id}")
    def get_book(book_id: int) -> Book:
        return _found(books, book_id)

    @app.put("/books/{book_id}")
    def replace_book(book_id: int, body: BookIn) -> Book:
        _found(books, book_id)
        if body.author_id not in authors:
            raise HTTPException(404, "no such author")
        book = Book(id=book_id, **body.model_dump())
        books[book_id] = book
        return book

    @app.delete("/books/{book_id}", status_code=204)
    def delete_book(book_id: int) -> Response:
        _found(books, book_id)
        del books[book_id]
        if on("book_delete_undocumented_status"):
            return Response(status_code=200)
        return Response(status_code=204)

    return app


def _found[T](items: dict[int, T], item_id: int) -> T:
    if item_id not in items:
        raise HTTPException(404, "not found")
    return items[item_id]


def _book_in(body: dict[str, Any], *, allow_negative_year: bool) -> BookIn:
    year = body.get("year")
    if allow_negative_year and isinstance(year, int) and not isinstance(year, bool) and year < 0:
        checked = BookIn.model_validate({**body, "year": 0})
        return checked.model_copy(update={"year": year})
    try:
        return BookIn.model_validate(body)
    except ValueError as error:
        raise HTTPException(422, "invalid book") from error


@contextmanager
def serve(app: ASGIApp) -> Iterator[str]:
    """Serve `app` on 127.0.0.1 on a free port for the block; yields its base URL."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    # In a copy of this context, so its log lines carry the caller's trace ID (rule 5).
    thread = threading.Thread(
        target=contextvars.copy_context().run, args=(server.run,), daemon=True
    )
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError("The sample service did not start.")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
