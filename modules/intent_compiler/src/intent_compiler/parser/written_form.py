"""The written form: the IR as YAML, or the same document as JSON from the front end (405).

YAML is read with safe_load semantics plus three refusals: anchors and aliases, duplicate keys
and files over 64 KB. An expression may be a string; it becomes a tree here. The IR models then
validate the document, and their errors are named by Step, field and rule code.
"""

import re
from collections.abc import Mapping
from typing import Any

import yaml
from pydantic import ValidationError

from intent_compiler.ir.issues import IntentRefusedError, Issue
from intent_compiler.ir.model import Intent
from intent_compiler.parser.expressions import parse_expression

MAX_BYTES = 64 * 1024
# The fields of each operation that hold an expression.
_EXPRESSION_FIELDS = {"filter": "where", "derive": "expression"}
_BOOL = "tag:yaml.org,2002:bool"

# SafeLoader's constructors, but YAML 1.2's booleans: only true and false. YAML 1.1 also reads
# yes, no, on and off as booleans, which would turn a join's `on:` key, or a country code `NO`,
# into true or false.
_Loader: Any = type("_Loader", (yaml.SafeLoader,), {})
_Loader.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != _BOOL]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    _BOOL, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)


def load_yaml(text: str) -> Intent:
    """The Intent written in `text`, or IntentRefusedError naming what is wrong and where."""
    if len(text.encode()) > MAX_BYTES:
        raise IntentRefusedError.one("too_large", f"An Intent file is at most {MAX_BYTES} bytes.")
    try:
        _refuse_anchors(text)
        _refuse_duplicate_keys(yaml.compose(text, Loader=_Loader))
        document = yaml.load(text, Loader=_Loader)  # noqa: S506 - a SafeLoader subclass
    except yaml.MarkedYAMLError as error:
        raise IntentRefusedError.one("invalid_yaml", _yaml_message(error)) from error
    except (yaml.YAMLError, RecursionError) as error:
        raise IntentRefusedError.one(
            "invalid_yaml", "The file is not YAML this reader accepts."
        ) from error
    return load_document(document)


def load_document(document: object) -> Intent:
    """An Intent from the plain data of the written form, expression strings parsed to trees."""
    if not isinstance(document, Mapping):
        raise IntentRefusedError.one("invalid_ir", "An Intent is a mapping with source and steps.")
    document = dict(document)
    steps = document.get("steps")
    if isinstance(steps, list):
        document["steps"] = [_parse_expressions(step) for step in steps]
    try:
        return Intent.model_validate(document)
    except ValidationError as error:
        raise IntentRefusedError(_issues(error, document)) from error


def _parse_expressions(step: object) -> object:
    if not isinstance(step, Mapping):
        return step
    field = _EXPRESSION_FIELDS.get(str(step.get("op")))
    value = step.get(field) if field else None
    if field is None or not isinstance(value, str):
        return step
    name = step.get("name")
    tree = parse_expression(value, step=name if isinstance(name, str) else None, field=field)
    return {**step, field: tree}


def _refuse_anchors(text: str) -> None:
    for event in yaml.parse(text, Loader=_Loader):
        if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None):
            mark = event.start_mark
            raise IntentRefusedError.one(
                "yaml_alias",
                f"Anchors and aliases are not accepted (line {mark.line + 1},"
                f" column {mark.column + 1}).",
            )


def _refuse_duplicate_keys(node: Any) -> None:
    if isinstance(node, yaml.MappingNode):
        seen: set[str] = set()
        for key, value in node.value:
            name = str(key.value)
            if name in seen:
                mark = key.start_mark
                raise IntentRefusedError.one(
                    "duplicate_key",
                    f"The key {name!r} appears twice (line {mark.line + 1},"
                    f" column {mark.column + 1}).",
                )
            seen.add(name)
            _refuse_duplicate_keys(value)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            _refuse_duplicate_keys(item)


def _yaml_message(error: Any) -> str:
    mark = error.problem_mark or error.context_mark
    where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
    return f"The file is not valid YAML: {error.problem or 'unreadable'}{where}."


_CODES = {
    "union_tag_invalid": "unknown_operation",
    "union_tag_not_found": "missing_field",
    "missing": "missing_field",
    "extra_forbidden": "unknown_field",
}


def _issues(error: ValidationError, document: Mapping[str, Any]) -> list[Issue]:
    steps = document.get("steps")
    details = error.errors(include_url=False, include_input=False)
    step_failed = any(
        detail["loc"][:1] == ("steps",) and len(detail["loc"]) > 1 for detail in details
    )
    issues = []
    for detail in details:
        location = detail["loc"]
        if location == ("steps",) and detail["type"] == "too_short" and step_failed:
            continue  # Pydantic counts only the Steps that validated; the real errors are above.
        step = None
        path: tuple[int | str, ...] = location
        if len(location) >= 2 and location[0] == "steps" and isinstance(location[1], int):
            raw = steps[location[1]] if isinstance(steps, list) else None
            name = raw.get("name") if isinstance(raw, Mapping) else None
            step = name if isinstance(name, str) else f"#{location[1] + 1}"
            # The tag the union picked, such as `filter`, is not part of the field's path.
            path = location[3:] if len(location) > 2 else ()
        code = _CODES.get(detail["type"], "invalid_value")
        if location == ("schema_version",):
            code = "unknown_schema_version"
        field = ".".join(str(part) for part in path) or None
        issues.append(Issue(code=code, message=detail["msg"], step=step, field=field))
    return issues
