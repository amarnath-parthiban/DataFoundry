"""The written form (ticket 405) and the IR it validates into (ticket 404)."""

from importlib.resources import files

import pytest

from intent_compiler.ir.issues import IntentRefusedError
from intent_compiler.ir.model import (
    Binary,
    Check,
    ColumnRef,
    DaysBetween,
    Filter,
    Intent,
    IsNull,
    LiteralValue,
    Not,
    canonical_json,
    intent_hash,
)
from intent_compiler.parser.expressions import parse_expression
from intent_compiler.parser.written_form import MAX_BYTES, load_document, load_yaml

LATE_ORDERS = files("intent_compiler").joinpath("examples/late_orders.yaml").read_text()


def _codes(text: str) -> list[str]:
    with pytest.raises(IntentRefusedError) as refused:
        load_yaml(text)
    return [issue.code for issue in refused.value.issues]


def _one_step(step: str) -> str:
    return f"source: s\nsteps:\n  - {{name: t, op: read, table: main.t}}\n  - {step}\n"


def test_the_demo_intent_reads() -> None:
    intent = load_yaml(LATE_ORDERS)
    assert intent.source == "northwind"
    assert [step.op for step in intent.steps] == [
        "read",
        "filter",
        "check",
        "derive",
        "aggregate",
        "sort",
        "export",
    ]
    late = intent.steps[1]
    assert isinstance(late, Filter)
    assert late.where == Binary(
        op=">", left=ColumnRef(name="shipped_date"), right=ColumnRef(name="required_date")
    )


def test_the_hash_is_of_the_canonical_json_and_ignores_how_it_was_written() -> None:
    tree = load_document(
        {
            "source": "s",
            "steps": [
                {"name": "t", "op": "read", "table": "main.t"},
                {
                    "name": "f",
                    "op": "filter",
                    "input": "t",
                    "where": {
                        "kind": "binary",
                        "op": ">",
                        "left": {"kind": "column", "name": "a"},
                        "right": {"kind": "literal", "type": "integer", "value": 1},
                    },
                },
            ],
        }
    )
    text = load_yaml(_one_step("{name: f, op: filter, input: t, where: 'a > 1'}"))
    assert tree == text
    assert intent_hash(tree) == intent_hash(text)
    assert canonical_json(tree).startswith('{"schema_version":1,"source":"s","steps":')
    assert Intent.model_validate_json(canonical_json(tree)) == tree


@pytest.mark.parametrize(
    ("text", "tree"),
    [
        ("a IS NULL", IsNull(operand=ColumnRef(name="a"))),
        ("a IS NOT NULL", Not(operand=IsNull(operand=ColumnRef(name="a")))),
        ("NOT (a)", Not(operand=ColumnRef(name="a"))),
        ('"Order Date" >= 1.50', None),
        ("days_between(a, b)", DaysBetween(start=ColumnRef(name="a"), end=ColumnRef(name="b"))),
        ("DATE '1998-01-01'", LiteralValue(type="date", value="1998-01-01")),
        ("DATE('1998-01-01')", LiteralValue(type="date", value="1998-01-01")),
        ("-5", LiteralValue(type="integer", value=-5)),
        ("'x'", LiteralValue(type="text", value="x")),
        ("TRUE", LiteralValue(type="boolean", value=True)),
        ("NULL", LiteralValue(type="null")),
        ("a <> b", Binary(op="!=", left=ColumnRef(name="a"), right=ColumnRef(name="b"))),
    ],
)
def test_expression_strings_become_trees(text: str, tree: object) -> None:
    parsed = load_document(
        {
            "source": "s",
            "steps": [
                {"name": "t", "op": "read", "table": "main.t"},
                {"name": "d", "op": "derive", "input": "t", "column": "c", "expression": text},
            ],
        }
    ).steps[1]
    if tree is not None:
        assert parsed.expression == tree  # type: ignore[union-attr]
    else:
        assert parsed.expression == Binary(  # type: ignore[union-attr]
            op=">=",
            left=ColumnRef(name="Order Date"),
            right=LiteralValue(type="decimal", value="1.50"),
        )


@pytest.mark.parametrize(
    "text",
    [
        "CAST(a AS INT)",
        "a::int",
        "t.a",
        "(SELECT 1)",
        "read_csv('x')",
        "upper(a)",
        "DATE(a)",
        "DATE(12)",
        "DATE('1998-01-01', 'x')",
        "DATE('1998-01-01', a)",
        "days_between(a)",
        "a || b",
        "*",
        "DROP TABLE x",
        "1e5",
        "a IS TRUE",
        "-a",
    ],
)
def test_anything_outside_the_whitelist_is_refused(text: str) -> None:
    with pytest.raises(IntentRefusedError) as refused:
        parse_expression(text, step="d", field="expression")
    (issue,) = refused.value.issues
    assert issue.code in ("unsupported_expression", "invalid_expression")
    assert (issue.step, issue.field) == ("d", "expression")


def test_deep_and_long_expressions_are_refused() -> None:
    assert _codes(_one_step(f"{{name: f, op: filter, input: t, where: '{'NOT ' * 40}a'}}")) == [
        "expression_too_deep"
    ]
    assert _codes(_one_step(f"{{name: f, op: filter, input: t, where: '{'a + ' * 300}a'}}")) == [
        "expression_too_long"
    ]


def test_yaml_aliases_duplicate_keys_and_large_files_are_refused() -> None:
    assert _codes("source: &s x\nsteps: [{name: t, op: read, table: *s}]\n") == ["yaml_alias"]
    assert _codes("source: x\nsource: y\nsteps: []\n") == ["duplicate_key"]
    assert _codes("source: x\n" + "#" * MAX_BYTES) == ["too_large"]
    assert _codes("source: [x\n") == ["invalid_yaml"]
    assert _codes("source: !!python/object:os.system x\nsteps: []\n") == ["invalid_yaml"]
    assert _codes("- just a list\n") == ["invalid_ir"]


def test_ir_errors_name_the_step_field_and_rule() -> None:
    with pytest.raises(IntentRefusedError) as refused:
        load_yaml(
            "schema_version: 2\nsource: s\nsteps:\n"
            "  - {name: t, op: read, table: main.t, extra: 1}\n"
            "  - {name: u, op: pivot, input: t}\n"
            "  - {name: v, op: select, input: t}\n"
        )
    found = {(issue.code, issue.step, issue.field) for issue in refused.value.issues}
    assert found == {
        ("unknown_schema_version", None, "schema_version"),
        ("unknown_field", "t", "extra"),
        ("unknown_operation", "u", None),
        ("missing_field", "v", "columns"),
    }


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ("{name: c, op: check, input: t, rule: not_null}", "takes only columns"),
        ("{name: c, op: check, input: t, rule: row_count, min: -1}", "whole numbers"),
        ("{name: c, op: check, input: t, rule: range, column: a}", "needs min or max"),
        ("{name: c, op: check, input: t, rule: range, column: a, min: soon}", "a number or"),
        ("{name: m, op: aggregate, input: t, measures: [{name: s, function: sum}]}", "a column"),
        ("{name: l, op: limit, input: t, count: -1}", "greater than or equal"),
        ("{name: 9x, op: distinct, input: t}", "should match pattern"),
    ],
)
def test_operation_arguments_are_checked(step: str, message: str) -> None:
    with pytest.raises(IntentRefusedError, match=message):
        load_yaml(_one_step(step))


def test_a_range_check_takes_dates() -> None:
    step = load_yaml(
        _one_step("{name: c, op: check, input: t, rule: range, column: d, min: '1996-07-01'}")
    ).steps[1]
    assert isinstance(step, Check)
    assert step.min == "1996-07-01"


def test_literals_must_fit_their_type() -> None:
    for literal in (
        {"type": "integer", "value": True},
        {"type": "decimal", "value": "1e5"},
        {"type": "date", "value": "1998-02-30"},
        {"type": "null", "value": 0},
    ):
        with pytest.raises(ValueError, match="does not fit"):
            LiteralValue.model_validate({"kind": "literal", **literal})


def test_only_true_and_false_are_booleans_so_on_and_no_stay_words() -> None:
    intent = load_yaml(
        "source: s\nsteps:\n"
        "  - {name: a, op: read, table: main.a}\n"
        "  - {name: b, op: read, table: main.b}\n"
        "  - {name: j, op: join, left: a, right: b, on: [{left: k, right: k}]}\n"
        "  - {name: n, op: select, input: j, columns: [no, yes, off]}\n"
    )
    assert intent.steps[3].columns == ("no", "yes", "off")  # type: ignore[union-attr]
