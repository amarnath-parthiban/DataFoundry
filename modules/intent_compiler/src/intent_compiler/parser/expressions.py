"""An expression string parsed by sqlglot and turned into ticket 404's tree (ticket 405).

The string never runs: only the tree is kept. Any node outside the whitelist is refused as
`unsupported_expression`: a function other than `days_between`, a subquery, a cast, a wildcard.
"""

import re
from collections.abc import Callable
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from intent_compiler.ir.issues import IntentRefusedError

MAX_LENGTH = 1_000
MAX_DEPTH = 32
_ARITHMETIC: dict[type[exp.Expr], str] = {
    exp.Add: "+",
    exp.Sub: "-",
    exp.Mul: "*",
    exp.Div: "/",
}
_COMPARISON: dict[type[exp.Expr], str] = {
    exp.EQ: "=",
    exp.NEQ: "!=",
    exp.LT: "<",
    exp.LTE: "<=",
    exp.GT: ">",
    exp.GTE: ">=",
}
_LOGICAL: dict[type[exp.Expr], str] = {exp.And: "and", exp.Or: "or"}
_INTEGER = re.compile(r"^\d+$")
_DECIMAL = re.compile(r"^\d+\.\d+$")
# Builds the refusal for one code and message, already naming the Step and field.
_Refuse = Callable[[str, str], IntentRefusedError]


def parse_expression(text: str, *, step: str | None = None, field: str | None = None) -> Any:
    """The tree, as the plain data the IR models validate, of the expression in `text`."""

    def refuse(code: str, message: str) -> IntentRefusedError:
        return IntentRefusedError.one(code, message, step=step, field=field)

    if len(text) > MAX_LENGTH:
        raise refuse("expression_too_long", f"An expression is at most {MAX_LENGTH} characters.")
    try:
        parsed = sqlglot.parse_one(text, dialect="duckdb")
    except (SqlglotError, RecursionError) as error:
        raise refuse("invalid_expression", "The expression does not parse.") from error
    return _tree(parsed, 0, refuse)


def _tree(node: exp.Expr, depth: int, refuse: _Refuse) -> Any:
    if depth > MAX_DEPTH:
        raise refuse("expression_too_deep", f"An expression nests at most {MAX_DEPTH} deep.")
    deeper = depth + 1
    if isinstance(node, exp.Paren):
        return _tree(node.this, depth, refuse)
    if isinstance(node, exp.Column):
        if node.table or not isinstance(node.this, exp.Identifier):
            raise refuse("unsupported_expression", "A column is named alone, never qualified.")
        return {"kind": "column", "name": node.this.this}
    if isinstance(node, exp.Literal):
        return _literal(node, negative=False, refuse=refuse)
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        return _literal(node.this, negative=True, refuse=refuse)
    if isinstance(node, exp.Boolean):
        return {"kind": "literal", "type": "boolean", "value": bool(node.this)}
    if isinstance(node, exp.Null):
        return {"kind": "literal", "type": "null", "value": None}
    if (
        isinstance(node, exp.Cast)
        and isinstance(node.this, exp.Literal)
        and node.this.is_string
        and node.to.this == exp.DataType.Type.DATE
    ):
        # `DATE '1998-01-01'` is a date literal, not a cast; every other cast is refused.
        return {"kind": "literal", "type": "date", "value": node.this.this}
    if (
        isinstance(node, exp.Date)
        and isinstance(node.this, exp.Literal)
        and node.this.is_string
        and [key for key, value in node.args.items() if value] == ["this"]
    ):
        # `DATE('1998-01-01')`, the same literal written as a call; no other function is.
        return {"kind": "literal", "type": "date", "value": node.this.this}
    for table in (_ARITHMETIC, _COMPARISON, _LOGICAL):
        op = table.get(type(node))
        if op is not None:
            return {
                "kind": "binary",
                "op": op,
                "left": _tree(node.this, deeper, refuse),
                "right": _tree(node.expression, deeper, refuse),
            }
    if isinstance(node, exp.Not):
        inner = node.this.unnest() if isinstance(node.this, exp.Paren) else node.this
        return {"kind": "not", "operand": _tree(inner, deeper, refuse)}
    if isinstance(node, exp.Is) and isinstance(node.expression, exp.Null):
        return {"kind": "is_null", "operand": _tree(node.this, deeper, refuse)}
    if (
        isinstance(node, exp.Anonymous)
        and str(node.this).lower() == "days_between"
        and len(node.expressions) == 2
    ):
        start, end = node.expressions
        return {
            "kind": "days_between",
            "start": _tree(start, deeper, refuse),
            "end": _tree(end, deeper, refuse),
        }
    raise refuse(
        "unsupported_expression",
        "Only columns, literals, + - * /, comparisons, and, or, not, IS NULL and"
        " days_between(a, b) are allowed.",
    )


def _literal(node: exp.Literal, *, negative: bool, refuse: _Refuse) -> Any:
    text = str(node.this)
    if node.is_string:
        if negative:
            raise refuse("unsupported_expression", "Only a number can be negative.")
        return {"kind": "literal", "type": "text", "value": text}
    if _INTEGER.match(text):
        return {
            "kind": "literal",
            "type": "integer",
            "value": -int(text) if negative else int(text),
        }
    if _DECIMAL.match(text):
        return {"kind": "literal", "type": "decimal", "value": f"-{text}" if negative else text}
    raise refuse("unsupported_expression", "A number is written as digits, with one decimal point.")
