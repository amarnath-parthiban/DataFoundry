"""ContractBreaker's own checks, ticket 303's class 6, as Schemathesis custom checks (ticket 305).

Schemathesis loads this module in its own process, from `SCHEMATHESIS_HOOKS`, for `st run` and
for `st replay`, so a Violation of an own check replays like any other. A check sends its extra
requests through `case.call`, to the base URL of the request it checks, so the run's rate limit
and credentials apply to them. None sends a method the run itself would not: the PUT and DELETE
checks only repeat a request Schemathesis already sent, which it sends to the sample service
alone (ticket 310).

- `safe_method_changes_nothing` (RFC 9110, 9.2.1): a GET that succeeded, sent again, answers
  the same. A service whose body changes on its own, such as a clock, fails it too; a person's
  Verdict rejects that.
- `repeated_request_same_effect` (RFC 9110, 9.2.2): a PUT that succeeded, sent again, answers
  the same; a DELETE that succeeded, sent again, leaves its collection (the path without its last
  segment, when it has a GET) as the first DELETE left it.
- `declared_invariant`: the one invariant a user declares, in `CONTRACTBREAKER_INVARIANT` as
  `<collection path> <field> <resource path>`, such as `/books author_id /authors/{author_id}`.
  After each DELETE that succeeded, every value of the field among the collection's items must
  resolve through the resource path. Only DELETEs are checked, as they are what removes what an
  item points to, and checking after every request costs one GET per value each time.
"""

import base64
import json
import os
import time
from typing import Any

import requests
import schemathesis

from contract_breaker.infrastructure.schemathesis_cli import INVARIANT_ENV, REQUEST_LOG_ENV

# Values already reported broken in this process, so the DELETE that broke the invariant is the
# one named, not every later DELETE that sees it still broken. A set: replay may check again.
_broken: set[str] = set()

# One kept-alive connection for every extra request: a new one each time leaves thousands of
# sockets in TIME_WAIT, which runs out of ports when `contract eval` runs cases in parallel.
_SESSION = requests.Session()


def _log(response: requests.Response, *args: Any, **kwargs: Any) -> None:
    """Append an extra request to the run's log, in the shape of an ndjson interaction:
    Schemathesis reports only its own requests, and these change the service too."""
    path = os.environ.get(REQUEST_LOG_ENV)
    if not path:  # a replay
        return
    request = response.request
    body = request.body.encode() if isinstance(request.body, str) else request.body
    if not isinstance(body, bytes | None):  # requests builds every body it sends here whole
        raise TypeError(f"A {type(body).__name__} body cannot be logged.")
    entry = {
        "sent_by": "own_check",
        "timestamp": time.time(),
        "request": {
            "method": request.method,
            "uri": request.url,
            "headers": {name: [_text(value)] for name, value in request.headers.items()},
            "body": None if body is None else {"$base64": base64.b64encode(body).decode()},
        },
        "response": {
            "status_code": response.status_code,
            "content": {"$base64": base64.b64encode(response.content).decode()},
        },
    }
    with open(path, "a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def _text(value: str | bytes) -> str:
    return value.decode("latin-1") if isinstance(value, bytes) else value


_SESSION.hooks["response"].append(_log)


@schemathesis.check
def safe_method_changes_nothing(ctx: Any, response: Any, case: Any) -> None:
    if case.method.upper() != "GET" or not _succeeded(response):
        return
    again = case.call(base_url=_base_url(response, case), session=_SESSION)
    if again.status_code != response.status_code or again.content != response.content:
        raise AssertionError(
            f"A GET changed the service: sent again, it answered {again.status_code}"
            + (" with a different body" if again.status_code == response.status_code else "")
        )


@schemathesis.check
def repeated_request_same_effect(ctx: Any, response: Any, case: Any) -> None:
    method = case.method.upper()
    if method not in {"PUT", "DELETE"} or not _succeeded(response):
        return
    base_url = _base_url(response, case)
    if method == "PUT":
        again = case.call(base_url=base_url, session=_SESSION)
        if again.status_code != response.status_code or again.content != response.content:
            raise AssertionError("A PUT sent again answered differently from the first")
        return
    collection = _get(case, case.path.rsplit("/", 1)[0] or "/")
    if collection is None:
        return
    before = collection.call(base_url=base_url, session=_SESSION)
    case.call(base_url=base_url, session=_SESSION)
    after = collection.call(base_url=base_url, session=_SESSION)
    if (before.status_code, before.content) != (after.status_code, after.content):
        raise AssertionError(
            f"A DELETE sent again changed {collection.path}, which the first had left as it was"
        )


@schemathesis.check
def declared_invariant(ctx: Any, response: Any, case: Any) -> None:
    declared = os.environ.get(INVARIANT_ENV)
    if not declared or case.method.upper() != "DELETE" or not _succeeded(response):
        return
    collection_path, field, resource_path = declared.split()
    base_url = _base_url(response, case)
    collection = _get(case, collection_path)
    listed = None if collection is None else collection.call(base_url=base_url, session=_SESSION)
    if listed is None or not _succeeded(listed):
        return
    values = {
        str(item[field]) for item in listed.json() if isinstance(item, dict) and field in item
    }
    for value in sorted(values - _broken):
        resource = _get(case, resource_path.replace(_parameter(resource_path), value))
        if (
            resource is not None
            and resource.call(base_url=base_url, session=_SESSION).status_code == 404
        ):
            _broken.add(value)
            raise AssertionError(
                f"Invariant broken: an item of {collection_path} has {field} {value},"
                f" which {resource_path} no longer finds"
            )


def _succeeded(response: Any) -> bool:
    return 200 <= int(response.status_code) < 300


def _base_url(response: Any, case: Any) -> str:
    """The base URL the checked request went to: `st replay` gives a case none of its own."""
    url = str(response.request.url).split("?", 1)[0]
    path = case.formatted_path
    return url[: -len(path)] if path and url.endswith(path) else url


def _parameter(path: str) -> str:
    start = path.index("{")
    return path[start : path.index("}", start) + 1]


def _get(case: Any, path: str) -> Any:
    """A GET case of the concrete `path`, when the spec has one; None otherwise."""
    operation = case.operation.schema.find_operation_by_path("GET", path)
    if operation is None:
        return None
    parts = zip(operation.path.split("/"), path.split("/"), strict=False)
    return operation.Case(
        path_parameters={part[1:-1]: value for part, value in parts if part.startswith("{")}
    )
