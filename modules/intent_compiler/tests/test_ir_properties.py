"""Invariants of the IR: an Intent survives its canonical JSON, and its hash with it."""

from hypothesis import given
from hypothesis import strategies as st

from intent_compiler.ir.model import (
    Binary,
    ColumnRef,
    DaysBetween,
    Derive,
    Expression,
    Filter,
    Intent,
    IsNull,
    LiteralValue,
    Not,
    Read,
    canonical_json,
    intent_hash,
)

_names = st.text(min_size=1, max_size=12)
_leaves = st.one_of(
    _names.map(lambda name: ColumnRef(name=name)),
    st.integers(-(10**12), 10**12).map(lambda n: LiteralValue(type="integer", value=n)),
    st.decimals(allow_nan=False, allow_infinity=False, places=2).map(
        lambda d: LiteralValue(type="decimal", value=f"{d:.2f}")
    ),
    _names.map(lambda text: LiteralValue(type="text", value=text)),
    st.booleans().map(lambda b: LiteralValue(type="boolean", value=b)),
    st.dates().map(lambda d: LiteralValue(type="date", value=d.isoformat())),
    st.just(LiteralValue(type="null")),
)
_expressions = st.recursive(
    _leaves,
    lambda inner: st.one_of(
        st.builds(
            Binary,
            op=st.sampled_from(["+", "-", "*", "/", "=", "!=", "<", "<=", ">", ">=", "and", "or"]),
            left=inner,
            right=inner,
        ),
        st.builds(Not, operand=inner),
        st.builds(IsNull, operand=inner),
        st.builds(DaysBetween, start=inner, end=inner),
    ),
    max_leaves=12,
)


@given(where=_expressions, derived=_expressions, column=_names)
def test_an_intent_survives_its_canonical_json(
    where: Expression, derived: Expression, column: str
) -> None:
    intent = Intent(
        source="s",
        steps=(
            Read(name="t", op="read", table="main.t"),
            Filter(name="f", op="filter", input="t", where=where),
            Derive(name="d", op="derive", input="f", column=column, expression=derived),
        ),
    )
    again = Intent.model_validate_json(canonical_json(intent))
    assert again == intent
    assert intent_hash(again) == intent_hash(intent)
