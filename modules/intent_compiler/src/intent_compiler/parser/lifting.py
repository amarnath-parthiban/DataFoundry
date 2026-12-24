"""The model's SQL, translated into an Intent's written form (ADR 0018, amended 2026-12-24).

The SQL is parsed and dropped, never run: the Intent goes through the same checks, Plan and
compiler as a written one, so what runs is the compiler's own SQL. The parts of a query that are
known are translated by type; any other part is refused by name."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

_DIALECTS = {"sqlite": "sqlite", "postgresql": "postgres"}
_MEASURES: dict[type[exp.Expr], str] = {
    exp.Count: "count",
    exp.Sum: "sum",
    exp.Avg: "avg",
    exp.Min: "min",
    exp.Max: "max",
}
_COMPARISONS = (exp.EQ, exp.NEQ, exp.LT, exp.LTE, exp.GT, exp.GTE)
_MIRRORED: dict[type[exp.Expr], type[exp.Binary]] = {
    exp.LT: exp.GT,
    exp.LTE: exp.GTE,
    exp.GT: exp.LT,
    exp.GTE: exp.LTE,
}
# The parts of a SELECT that are translated; any other one that is present is refused.
_PARTS = {"expressions", "from_", "joins", "where", "group", "having", "order", "limit"}
_PARTS |= {"distinct", "with_"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# What a translation reads of a source; `validation.catalog`, a layer above, has these shapes.
class _Column(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def family(self) -> str: ...
    @property
    def nullable(self) -> bool: ...


class _Table(Protocol):
    @property
    def qualified_name(self) -> str: ...
    @property
    def columns(self) -> Sequence[_Column]: ...
    @property
    def keys(self) -> Sequence[Sequence[str]]: ...


class _Source(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def tables(self) -> Sequence[_Table]: ...


class LiftError(ValueError):
    """The SQL does not fit the operations. The message names the part, never a value."""


@dataclass
class _Relation:
    """A Step's output as the query sees it: each visible column's name in the Step."""

    step: str
    columns: dict[str, str]
    dates: set[str] = field(default_factory=set)  # the Step's columns that hold dates
    # The table's Keys that hold no null, in the Step's columns; none for a query's output.
    keys: list[set[str]] = field(default_factory=list)
    keyed: bool = False  # whether the table has such a Key, named by the query or not


def lift(sql: str, source: _Source) -> dict[str, Any]:
    """The Intent, in its written form, that gives the rows of `sql`. Raises LiftError."""
    try:
        parsed = sqlglot.parse(sql, dialect=_DIALECTS.get(source.kind, "duckdb"))
        statements = [statement for statement in parsed if statement is not None]
        if len(statements) != 1:
            raise LiftError("more than one statement" if statements else "no statement")
        lifter = _Lifter(source)
        lifter.query(statements[0], {})
    except SqlglotError as error:
        raise LiftError("a part that does not parse") from error
    except RecursionError as error:
        raise LiftError("too many levels") from error
    return {"source": source.name, "steps": lifter.steps}


class _Lifter:
    def __init__(self, source: _Source) -> None:
        self.source = source
        self.steps: list[dict[str, Any]] = []

    def add(self, op: str, **fields: Any) -> str:
        name = f"s{len(self.steps) + 1}"
        self.steps.append({"name": name, "op": op, **fields})
        return name

    def query(self, node: exp.Expr, outer: Mapping[str, _Relation]) -> _Relation:
        if not isinstance(node, exp.Select):
            raise LiftError(f"a {node.key}")
        _only(node, *_PARTS)
        if not node.args.get("from_"):
            raise LiftError("no table")
        ctes = dict(outer)
        if with_ := node.args.get("with_"):
            _only(with_, "expressions")
            for cte in with_.expressions:
                _only(cte, "this", "alias", "materialized")
                _only(cte.args["alias"], "this")
                ctes[cte.alias.lower()] = self.query(cte.this, ctes)

        where = _conjuncts(node.args.get("where"))
        scope = self._tables(node, where, ctes)
        if where:
            scope.step = self.add("filter", input=scope.step, where=_text(where, scope.tidy))
        return self._output(node, scope)

    def _tables(
        self, node: exp.Select, where: list[exp.Expr], ctes: Mapping[str, _Relation]
    ) -> "_Scope":
        """The FROM and its joins, read and joined. Conditions of a join that are not between two
        columns move to `where`, and a join without a condition takes one from there."""
        joins = node.args.get("joins") or []
        tables = [node.args["from_"].this, *(join.this for join in joins)]
        relations: dict[str, _Relation] = {}
        for table in tables:
            alias = table.alias_or_name.lower()
            if alias in relations:
                raise LiftError("a repeated table name")
            relations[alias] = self._relation(table, ctes)
        scope = _Scope(self, relations)
        if not joins:
            return scope
        for join in joins:
            _only(join, "this", "on", "side", "kind")
        # Only the columns the query names go into a join, each under a name of its own.
        used = {scope.find(c) for c in _columns(node)}
        stars = any(isinstance(p.unalias(), exp.Star) or p.is_star for p in node.expressions)
        for alias, relation in relations.items():
            kept = [c for c in relation.columns.values() if stars or (alias, c) in used]
            if not kept:
                raise LiftError("a joined table that nothing names")
            step = self.add("select", input=relation.step, columns=kept)
            names = {c: f"{alias}__{c}" for c in kept}
            relation.step = self.add("rename", input=step, columns=names)
            relation.columns = {n: names[c] for n, c in relation.columns.items() if c in names}
            relation.dates = {names[c] for c in relation.dates if c in names}
            relation.keys = [{names[c] for c in k} for k in relation.keys if k <= names.keys()]
        aliases = list(relations)
        step = relations[aliases[0]].step
        for position, join in enumerate(joins, start=1):
            step = self._join(join, step, aliases[:position], aliases[position], scope, where)
        scope.step = step
        return scope

    def _join(
        self,
        join: exp.Expr,
        step: str,
        joined: list[str],
        alias: str,
        scope: "_Scope",
        where: list[exp.Expr],
    ) -> str:
        side, kind = join.text("side").upper(), join.text("kind").upper()
        if side not in ("", "LEFT") or kind not in ("", "INNER", "OUTER", "CROSS"):
            raise LiftError(f"a {side or kind} join")
        how = "left" if side else "inner"
        pairs = []

        def pair(condition: exp.Expr) -> bool:
            if not isinstance(condition, exp.EQ):
                return False
            sides = condition.this, condition.expression
            if not all(isinstance(s, exp.Column) for s in sides):
                return False
            for left, right in (sides, sides[::-1]):
                (a, one), (b, other) = scope.place(left), scope.place(right)
                if a in joined and b == alias:
                    pairs.append({"left": one, "right": other})
                    return True
            return False

        rest = [c for c in _conjuncts(join.args.get("on")) if not pair(c)]
        if rest and how == "left":
            raise LiftError("a condition on a left join that is not between two columns")
        where.extend(rest)
        if not pairs and how == "inner":
            where[:] = [c for c in where if not pair(c)]
        if not pairs:
            raise LiftError("a join without a condition")
        right = scope.relations[alias].step
        return self.add("join", left=step, right=right, how=how, on=pairs)

    def _relation(self, table: exp.Expr, ctes: Mapping[str, _Relation]) -> _Relation:
        if isinstance(table.args.get("alias"), exp.TableAlias):
            _only(table.args["alias"], "this")
        if isinstance(table, exp.Subquery):
            _only(table, "this", "alias")
            return self.query(table.this, ctes)
        if not isinstance(table, exp.Table) or not isinstance(table.this, exp.Identifier):
            raise LiftError("a source that is not a table")
        _only(table, "this", "alias", "db")
        name, schema = table.name.lower(), table.db.lower()
        if not schema and name in ctes:
            found = ctes[name]
            return _Relation(found.step, dict(found.columns), set(found.dates))
        wanted = [schema, name] if schema else [name]
        known = [
            t
            for t in self.source.tables
            if t.qualified_name.lower().split(".")[-len(wanted) :] == wanted
        ]
        if len(known) != 1:
            raise LiftError("an unknown table")
        filled = {c.name for c in known[0].columns if not c.nullable}
        keys = [set(key) for key in known[0].keys if set(key) <= filled]
        return _Relation(
            self.add("read", table=known[0].qualified_name),
            {c.name.lower(): c.name for c in known[0].columns},
            {c.name for c in known[0].columns if c.family == "temporal"},
            keys,
            bool(keys),
        )

    def _output(self, node: exp.Select, scope: "_Scope") -> _Relation:
        projections: list[tuple[str, exp.Expr]] = []
        for item in node.expressions:
            if isinstance(item, exp.Star) or (isinstance(item, exp.Column) and item.is_star):
                _only(item if isinstance(item, exp.Star) else item.this)
                only = item.table.lower() if isinstance(item, exp.Column) else None
                for alias, relation in scope.relations.items():
                    if only in (None, alias):
                        projections += [
                            (name, exp.column(name, table=alias)) for name in relation.columns
                        ]
            else:
                own = item.name if isinstance(item, exp.Column) else ""
                projections.append(((item.alias or own).lower(), item.unalias()))
        aliases = {name: value for name, value in projections if name}
        order = node.args.get("order")
        shown = [value for _, value in projections]
        keys = [
            (aliases.get(o.this.name.lower(), o.this) if _bare(o.this) else _at(o.this, shown), o)
            for o in (order.expressions if order else ())
        ]
        for _, o in keys:
            _only(o, "this", "desc", "nulls_first")
            # An Intent sorts nulls last. SQL that says nothing takes that; SQL that asks for them
            # first, against its own dialect's default, is not what the Intent would do.
            usual = bool(o.args.get("desc")) is (self.source.kind == "postgresql")
            if o.args.get("nulls_first") and not usual:
                raise LiftError("a NULLS FIRST")
        having = [
            c.transform(lambda n: scope.meant(n, aliases).copy())
            for c in _conjuncts(node.args.get("having"))
        ]
        group = node.args.get("group")
        if group or any(e.find(*_MEASURES) for e in [*shown, *having, *(k for k, _ in keys)]):
            if group:
                _only(group, "expressions")
            groups = [
                scope.meant(g, aliases) if _bare(g) else _at(g, shown)
                for g in (group.expressions if group else ())
            ]
            scope.aggregate(groups, [*shown, *having, *(k for k, _ in keys)])
            if having:
                scope.step = self.add("filter", input=scope.step, where=_text(having, scope.tidy))
        elif having:
            raise LiftError("a HAVING without a group")

        out = [scope.named(value) for value in shown]
        if len(set(out)) != len(out):
            raise LiftError("a column shown twice")
        by = [
            {"column": scope.named(value), "descending": bool(o.args.get("desc"))}
            for value, o in keys
        ]
        if node.args.get("distinct"):
            if node.args["distinct"].args.get("on"):
                raise LiftError("a DISTINCT ON")
            if not {k["column"] for k in by} <= set(out):
                raise LiftError("a DISTINCT sorted by a column it drops")
            step = self.add("select", input=scope.step, columns=out)
            scope.step = self.add("distinct", input=step)
        if by:
            scope.step = self.add("sort", input=scope.step, by=by)
        if limit := node.args.get("limit"):
            _only(limit, "expression")
            count = limit.args.get("expression")
            if not by or not isinstance(count, exp.Literal) or not count.name.isdecimal():
                raise LiftError("a LIMIT without an order or a number")
            scope.step = self.add("limit", input=scope.step, count=int(count.name))
        step = self.add("select", input=scope.step, columns=out)
        names = [name or column for (name, _), column in zip(projections, out, strict=True)]
        changed = {c: n for c, n in zip(out, names, strict=True) if c != n}
        if changed and len(set(names)) == len(names):
            step = self.add("rename", input=step, columns=changed)
        else:
            names = out
        dates = {n for c, n in zip(out, names, strict=True) if c in scope.dates}
        return _Relation(step, {n.lower(): n for n in names}, dates)


class _Scope:
    """The columns a SELECT's expressions may name, and the Step that holds them now."""

    def __init__(self, lifter: _Lifter, relations: dict[str, _Relation]) -> None:
        self.lifter = lifter
        self.relations = relations
        self.step = next(iter(relations.values())).step
        self.names = [name for relation in relations.values() for name in relation.columns]
        # After an aggregate: the column that holds each grouped or measured expression.
        self.known: dict[str, str] | None = None
        self.kept_dates: set[str] = set()
        self.derived: dict[str, str] = {}  # an expression's text: the column made for it

    @property
    def dates(self) -> set[str]:
        if self.known is not None:
            return self.kept_dates
        return {c for relation in self.relations.values() for c in relation.dates}

    def find(self, column: exp.Expr) -> tuple[str, str]:
        name, table = column.name.lower(), column.text("table").lower()
        found = [
            (alias, relation.columns[name])
            for alias, relation in self.relations.items()
            if table in ("", alias) and name in relation.columns
        ]
        if len(found) != 1:
            raise LiftError("an ambiguous column" if found else "an unknown column")
        return found[0]

    place = find

    def meant(self, node: exp.Expr, aliases: Mapping[str, exp.Expr]) -> exp.Expr:
        """What a name in a GROUP BY or a HAVING stands for: an output alias, or itself. Where a
        column has the name too, databases differ, so the two must be the same."""
        if not _bare(node) or node.name.lower() not in aliases:
            return node
        name, value = node.name.lower(), aliases[node.name.lower()]
        same = isinstance(value, exp.Column) and value.name.lower() == name
        if self.names.count(name) == 1 and not same:
            raise LiftError("a name that is both a column and an alias")
        return value

    def tidy(self, node: exp.Expr) -> exp.Expr:
        """The expression over the Step's own columns, in the Intent's expression language."""
        if self.known is not None and (held := self.known.get(self._id(node))):
            return exp.column(held, quoted=True)
        if isinstance(node, exp.Column):
            if self.known is not None:
                raise LiftError("a column that is neither grouped nor measured")
            return exp.column(self.find(node)[1], quoted=True)
        if isinstance(node, exp.In):
            options = node.expressions
            if not options or node.args.get("query"):
                raise LiftError("a subquery")
            _only(node, "this", "expressions")
            any_of = [self.tidy(exp.EQ(this=node.this.copy(), expression=o)) for o in options]
            return exp.paren(exp.or_(*any_of, copy=False))
        if isinstance(node, exp.Between):
            _only(node, "this", "low", "high")
            low = exp.GTE(this=node.this.copy(), expression=node.args["low"])
            high = exp.LTE(this=node.this.copy(), expression=node.args["high"])
            return exp.paren(exp.and_(self.tidy(low), self.tidy(high), copy=False))
        if isinstance(node, _COMPARISONS):
            return self._comparison(node)
        if days := _days(node):
            start, end = (self.tidy(d) for d in days)
            return exp.Anonymous(this="days_between", expressions=[start, end])
        if isinstance(node, (exp.Select, exp.Subquery, exp.Exists)):
            raise LiftError("a subquery")
        if isinstance(node, (*_MEASURES, exp.Window)):
            raise LiftError("a window")
        copy = node.copy()
        for part, value in node.args.items():
            if isinstance(value, exp.Expr):
                copy.set(part, self.tidy(value))
            elif isinstance(value, list):
                copy.set(part, [self.tidy(v) if isinstance(v, exp.Expr) else v for v in value])
        return copy

    def _comparison(self, node: exp.Expr) -> exp.Expr:
        left, right = node.this, node.expression
        kind = type(node)
        if isinstance(left, exp.Literal) and not isinstance(right, exp.Literal):
            left, right, kind = right, left, _MIRRORED.get(kind, kind)
        if (dated := _year(left)) and isinstance(right, exp.Literal) and right.name.isdecimal():
            first, after = (_date(f"{int(right.name) + n:04}-01-01") for n in (0, 1))
            column = self.tidy(dated)
            inside = [
                exp.GTE(this=column, expression=first),
                exp.LT(this=column.copy(), expression=after),
            ]
            if kind is exp.EQ:
                return exp.paren(exp.and_(*inside, copy=False))
            if kind is exp.NEQ:
                outside = [
                    exp.LT(this=column, expression=first),
                    exp.GTE(this=column.copy(), expression=after),
                ]
                return exp.paren(exp.or_(*outside, copy=False))
            if kind in (exp.LT, exp.GTE):
                return kind(this=column, expression=first)
            bound = exp.GTE if kind is exp.GT else exp.LT
            return bound(this=column, expression=after)
        one, other = self.tidy(left), self.tidy(right)
        # SQL compares a date with text; the Intent's language wants a date.
        if (
            isinstance(one, exp.Column)
            and one.name in self.dates
            and isinstance(right, exp.Literal)
            and right.is_string
            and _DATE.match(right.name)
        ):
            other = _date(right.name)
        return kind(this=one, expression=other)

    def _id(self, node: exp.Expr) -> str:
        """One text for the same expression, however its columns are qualified."""

        def plain(n: exp.Expr) -> exp.Expr:
            return exp.column("__".join(self.find(n))) if isinstance(n, exp.Column) else n

        return str(node.unnest().transform(plain).sql())

    def named(self, value: exp.Expr) -> str:
        """The Step's column that holds `value`, derived first when it is worked out."""
        tidy = self.tidy(value).unnest()
        if isinstance(tidy, exp.Column):
            return str(tidy.name)
        text = tidy.sql("duckdb")
        if text not in self.derived:
            self.derived[text] = column = f"value_{len(self.lifter.steps)}"
            self.step = self.lifter.add("derive", input=self.step, column=column, expression=text)
        return self.derived[text]

    def _fixed(self, column: exp.Expr, groups: list[exp.Expr]) -> bool:
        """Whether the column has one value in a group: `groups` hold a Key of its table. Where
        the table has no known Key, a `check` Step proves the grouped columns are one, or stops
        the run before any row is shown."""
        alias, _ = self.find(column)
        relation = self.relations[alias]
        plain = [self.find(g) for g in (g.unnest() for g in groups) if isinstance(g, exp.Column)]
        grouped = {name for owner, name in plain if owner == alias}
        if relation.keyed or not grouped:
            return any(key <= grouped for key in relation.keys)
        relation.keys, relation.keyed = [grouped], True
        self.lifter.add("check", input=relation.step, rule="unique", columns=sorted(grouped))
        return True

    def aggregate(self, groups: list[exp.Expr], shown: list[exp.Expr]) -> None:
        """Group, then measure what `shown` measures. A column that is shown and not grouped
        becomes a group too where a grouped Key fixes its value, so it splits no group."""
        measured = {self._id(m): m for e in shown for m in e.find_all(*_MEASURES)}
        if any(isinstance(m.parent, exp.Window) for m in measured.values()):
            raise LiftError("a window")
        if groups:
            grouped = {self._id(g) for g in groups}
            for value in shown:
                if self._id(value) not in grouped:
                    loose = [c for c in value.find_all(exp.Column) if not _inside(c, _MEASURES)]
                    loose = [c for c in loose if self._id(c) not in grouped]
                    if not all(self._fixed(c, groups) for c in loose):
                        raise LiftError("a column that is neither grouped nor measured")
                    groups = [*groups, *loose]
                    grouped |= {self._id(c) for c in loose}
        held = {self._id(g): self.named(g) for g in groups}
        dates = {c for c in held.values() if c in self.dates}
        measures: list[dict[str, str]] = []
        distinct = None
        for text, measure in measured.items():
            _only(measure, "this", "big_int")
            made = {"name": f"measure_{len(measures)}", "function": _MEASURES[type(measure)]}
            value = measure.this
            if isinstance(value, exp.Distinct):
                if len(measured) > 1 or len(value.expressions) != 1:
                    raise LiftError("a DISTINCT inside a measure beside another one")
                value = distinct = value.expressions[0]
            if value is not None and not isinstance(value, (exp.Star, exp.Literal)):
                made["column"] = self.named(value)
                if made["column"] in self.dates and made["function"] in ("min", "max"):
                    dates.add(made["name"])
            elif distinct is not None or made["function"] != "count":
                raise LiftError("a measure of a constant")
            held[text] = made["name"]
            measures.append(made)
        by = list(dict.fromkeys(held[self._id(g)] for g in groups))
        if distinct is not None:
            kept = list(dict.fromkeys([*by, measures[0]["column"]]))
            self.step = self.lifter.add("select", input=self.step, columns=kept)
            self.step = self.lifter.add("distinct", input=self.step)
        if measures:
            self.step = self.lifter.add(
                "aggregate", input=self.step, group_by=by, measures=measures
            )
        else:
            self.step = self.lifter.add("select", input=self.step, columns=by)
            self.step = self.lifter.add("distinct", input=self.step)
        self.known, self.kept_dates, self.derived = held, dates, {}


def _only(node: exp.Expr, *known: str) -> None:
    """Refuse a part of `node` that the translation does not read, such as a sample of a table."""
    if extra := {part for part, value in node.args.items() if value} - set(known):
        raise LiftError(f"a {min(extra).strip('_')}")


def _conjuncts(node: exp.Expr | None) -> list[exp.Expr]:
    """The conditions that must all hold, from a WHERE, a HAVING or an ON."""
    if node is None:
        return []
    inner = node.this if isinstance(node, (exp.Where, exp.Having)) else node
    return list(inner.flatten()) if isinstance(inner, exp.And) else [inner]


def _text(conditions: list[exp.Expr], tidy: Callable[[exp.Expr], exp.Expr]) -> str:
    parts = [tidy(c) for c in conditions]
    whole = exp.and_(*parts, copy=False) if len(parts) > 1 else parts[0]
    return whole.sql("duckdb")


def _columns(node: exp.Select) -> list[exp.Expr]:
    """Every column the SELECT itself names, leaving out its subqueries' own and any name that
    is only an output alias."""
    aliases = {item.alias.lower() for item in node.expressions if item.alias}
    joins = [j.args["on"] for j in node.args.get("joins") or [] if j.args.get("on")]
    parts = [node.args.get(p) for p in ("where", "group", "having", "order")]
    found = [
        c
        for part in [*node.expressions, *joins, *(p for p in parts if p is not None)]
        for c in part.find_all(exp.Column)
        if not c.is_star
    ]
    return [c for c in found if c.table or c.name.lower() not in aliases or not _bare(c)]


def _at(node: exp.Expr, shown: list[exp.Expr]) -> exp.Expr:
    """The output column a GROUP BY or ORDER BY names by its position, or the expression itself."""
    if not isinstance(node, exp.Literal):
        return node
    if not node.name.isdecimal() or not 0 < int(node.name) <= len(shown):
        raise LiftError("a constant to group or sort by")
    return shown[int(node.name) - 1]


def _bare(node: exp.Expr) -> bool:
    return isinstance(node, exp.Column) and not node.table


def _inside(node: exp.Expr, kinds: Mapping[type[exp.Expr], str]) -> bool:
    return node.find_ancestor(*kinds) is not None


def _date(day: str) -> exp.Expr:
    return exp.cast(exp.Literal.string(day), "date")


def _year(node: exp.Expr) -> exp.Expr | None:
    """The date column whose year `node` takes, in any of the ways the dialects write it."""
    if isinstance(node, exp.Cast):
        return _year(node.this)
    if isinstance(node, exp.TimeToStr):
        whole = node.text("format") == "%Y"
    elif isinstance(node, exp.Extract):
        whole = node.this.name.upper() == "YEAR"
    else:
        whole = isinstance(node, exp.Year)
    if not whole:
        return None
    _only(node, "this", "format", "expression", "date_part")
    date = node.expression if isinstance(node, exp.Extract) else node.this
    while isinstance(date, (exp.Cast, exp.Paren, exp.TsOrDsToDate, exp.TsOrDsToTimestamp)):
        date = date.this
    return date if isinstance(date, exp.Column) else None


def _days(node: exp.Expr) -> tuple[exp.Expr, exp.Expr] | None:
    """The start and end of a count of days: `julianday(end) - julianday(start)`."""
    if not isinstance(node, exp.Sub):
        return None
    sides = [node.expression.unnest(), node.this.unnest()]
    if all(
        isinstance(s, exp.Anonymous) and s.name.lower() == "julianday" and len(s.expressions) == 1
        for s in sides
    ):
        start, end = (s.expressions[0] for s in sides)
        return start, end
    return None


def output_step(output: str, title: str, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The Step for the file or page asked for beside the SQL, which a SELECT cannot say. None
    for plain rows; the checks of any Intent judge the title."""
    made: dict[str, Any] = {"name": f"s{len(steps) + 1}", "input": steps[-1]["name"]}
    if output in ("csv", "parquet"):
        return [{**made, "op": "export", "folder": title, "format": output}]
    return [{**made, "op": "report", "title": title}] if output == "page" else []
