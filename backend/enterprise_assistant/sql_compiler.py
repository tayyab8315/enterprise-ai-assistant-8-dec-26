"""Fail-closed SQLGlot AST to SQLAlchemy Core compiler.

Never execute the original SQL. Only explicitly supported AST shapes become
SQLAlchemy expressions; all physical sources are policy-filtered relations.
"""
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlalchemy import and_, case, distinct, extract, func, literal, not_, or_, select
from sqlalchemy.sql import quoted_name

from .business_policy import authorized_source
from .security import AuthorizationFailed


class QueryRejected(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def reject(code="unsupported_sql"):
    raise QueryRejected(code)


def only(node, *allowed):
    if any(k not in allowed and v is not None and v is not False and v != []
           for k, v in node.args.items()):
        reject()


def identifier(node):
    if not isinstance(node, exp.Identifier):
        reject()
    only(node, "this", "quoted")
    name = node.name
    if not name or len(name) > 128 or any(ord(c) < 32 for c in name):
        reject()
    return name


def alias_name(node):
    only(node, "this")
    return identifier(node.this)


def uint(node):
    if not isinstance(node, exp.Literal) or node.is_string or not re.fullmatch(r"[0-9]{1,9}", node.this):
        reject("invalid_limit")
    return int(node.this)


def parse_select(sql):
    if len(sql) > 16000 or any(x in sql for x in ("/*", "--", "#", "\x00")):
        reject("unsafe_sql")
    try:
        trees = sqlglot.parse(sql, read="mysql")
    except (SqlglotError, RecursionError):
        reject("invalid_sql")
    if len(trees) != 1 or type(trees[0]) is not exp.Select:
        reject("select_only")
    tree = trees[0]
    if sum(1 for _ in tree.walk()) > 500:
        reject("query_too_complex")
    return tree


def cte_entries(tree):
    node = tree.args.get("with_") or tree.args.get("with")
    if node is None:
        return ()
    only(node, "expressions")
    if not 1 <= len(node.expressions) <= 6:
        reject("cte_limit")
    entries = []
    for item in node.expressions:
        if type(item) is not exp.CTE:
            reject()
        only(item, "this", "alias")
        name = alias_name(item.args["alias"])
        if type(item.this) is not exp.Select or name.casefold() in {n.casefold() for n, _ in entries}:
            reject("invalid_cte")
        entries.append((name, item.this))
    return tuple(entries)


def physical_tables(tree, authorized_names):
    entries = cte_entries(tree)
    names = {n for n, _ in entries}
    if {n.casefold() for n in names} & {n.casefold() for n in authorized_names}:
        reject("cte_shadows_table")
    # Only a single outer WITH is supported. No recursive/nested CTEs.
    for child in tree.find_all(exp.Select):
        if child is not tree and cte_entries(child):
            reject("nested_cte_unsupported")
    result = set()
    for table in tree.find_all(exp.Table):
        only(table, "this", "alias")
        name = identifier(table.this)
        if name not in names:
            result.add(name)
    return result


@dataclass(frozen=True)
class CompiledQuery:
    statement: object
    visible_limit: int
    probe_limit: int
    capped: bool


class Compiler:
    def __init__(self, grants, tables, tenant, max_rows=200, *, ctes=None, depth=0):
        self.grants, self.tables, self.tenant = grants, tables, tenant
        self.max_rows = max_rows
        self.sources = {}
        self.labels = {}
        self.ctes = dict(ctes or {})
        self.depth = depth

    def nested(self, node):
        if self.depth >= 4 or type(node) is not exp.Select:
            reject("nested_query_unsupported")
        if cte_entries(node):
            reject("nested_cte_unsupported")
        child = Compiler(self.grants, self.tables, self.tenant, self.max_rows,
                         ctes=self.ctes, depth=self.depth + 1)
        # No implicit correlation or top-level preview limit on nested queries.
        return child.compile(node, nested=True).statement.correlate(None)

    def source(self, node):
        if type(node) is exp.Subquery:
            only(node, "this", "alias")
            if not node.args.get("alias"):
                reject("derived_alias_required")
            alias = alias_name(node.args["alias"])
            relation = self.nested(node.this).subquery(quoted_name(alias, True))
        elif type(node) is exp.Table:
            only(node, "this", "alias")
            name = identifier(node.this)
            alias = alias_name(node.args["alias"]) if node.args.get("alias") else name
            if name in self.ctes:
                relation = self.ctes[name] if alias == name else self.ctes[name].alias(quoted_name(alias, True))
            else:
                if name not in self.grants or name not in self.tables:
                    raise AuthorizationFailed()
                relation = authorized_source(self.tables[name], self.grants[name], self.tenant).alias(
                    quoted_name(alias, True))
        else:
            reject()
        if alias.casefold() in {a.casefold() for a in self.sources} or len(self.sources) >= 8:
            reject("invalid_source_alias")
        self.sources[alias] = relation
        return relation

    def ordered(self, item, *, labels=False):
        only(item, "this", "desc", "nulls_first")
        if isinstance(item.this, exp.Literal):
            reject("ordinal_order_unsupported")
        value = self.expression(item.this, labels=labels)
        desc = bool(item.args.get("desc"))
        if item.args.get("nulls_first") is not None and item.args["nulls_first"] != (not desc):
            reject("unsupported_null_order")
        return value.desc() if desc else value.asc()

    def expression(self, node, *, labels=False):
        if node is None:
            reject()
        kind = type(node).__name__
        if kind == "Column":
            only(node, "this", "table")
            name = identifier(node.this)
            table = node.args.get("table")
            if table is not None:
                alias = identifier(table)
                if alias not in self.sources or name not in self.sources[alias].c:
                    raise AuthorizationFailed()
                return self.sources[alias].c[name]
            if labels and name in self.labels:
                # Reject ambiguous alias/column collisions unless both refer to the same column.
                found = [s.c[name] for s in self.sources.values() if name in s.c]
                if found and (len(found) != 1 or not self.labels[name].compare(found[0])):
                    reject("ambiguous_output_alias")
                return self.labels[name]
            found = [s.c[name] for s in self.sources.values() if name in s.c]
            if len(found) != 1:
                reject("unknown_or_ambiguous_column")
            return found[0]
        if kind == "Literal":
            only(node, "this", "is_string")
            if node.is_string:
                if len(node.this) > 4000:
                    reject("literal_too_large")
                return literal(node.this)
            try:
                number = Decimal(node.this)
                if not number.is_finite() or len(node.this) > 60 or abs(number.adjusted()) > 30:
                    reject("invalid_number")
                return literal(int(number) if number == number.to_integral_value() else number)
            except (InvalidOperation, ValueError, OverflowError):
                reject("invalid_number")
        if kind == "Null":
            only(node)
            return literal(None)
        if kind == "Boolean":
            only(node, "this")
            return literal(bool(node.this))
        if kind == "Paren":
            only(node, "this")
            return self.expression(node.this, labels=labels)
        if kind in {"EQ", "NEQ", "GT", "GTE", "LT", "LTE", "Add", "Sub", "Mul", "Div",
                    "And", "Or", "Like"}:
            # SQLGlot may record division metadata; do not silently ignore it.
            only(node, "this", "expression")
            a = self.expression(node.this, labels=labels)
            b = self.expression(node.expression, labels=labels)
            return {"EQ": lambda: a == b, "NEQ": lambda: a != b, "GT": lambda: a > b,
                    "GTE": lambda: a >= b, "LT": lambda: a < b, "LTE": lambda: a <= b,
                    "Add": lambda: a + b, "Sub": lambda: a - b, "Mul": lambda: a * b,
                    "Div": lambda: a / b, "And": lambda: and_(a,b), "Or": lambda: or_(a,b),
                    "Like": lambda: a.like(b)}[kind]()
        if kind in {"Neg", "Not"}:
            only(node, "this")
            value = self.expression(node.this, labels=labels)
            return -value if kind == "Neg" else not_(value)
        if kind == "Is":
            only(node, "this", "expression")
            if not isinstance(node.expression, exp.Null):
                reject()
            return self.expression(node.this, labels=labels).is_(None)
        if kind == "Between":
            only(node, "this", "low", "high")
            return self.expression(node.this, labels=labels).between(
                self.expression(node.args["low"], labels=labels),
                self.expression(node.args["high"], labels=labels))
        if kind == "Exists":
            only(node, "this")
            return self.nested(node.this).exists()
        if kind == "Subquery":
            only(node, "this")
            stmt = self.nested(node.this)
            if len(stmt.selected_columns) != 1:
                reject("scalar_subquery_shape")
            return stmt.scalar_subquery()
        if kind == "In":
            only(node, "this", "expressions", "query")
            query = node.args.get("query")
            if query is not None:
                if node.expressions:
                    reject()
                if type(query) is exp.Subquery:
                    only(query, "this")
                    query = query.this
                stmt = self.nested(query)
                if len(stmt.selected_columns) != 1:
                    reject("in_subquery_shape")
                return self.expression(node.this, labels=labels).in_(stmt)
            if not 1 <= len(node.expressions) <= 100 or any(
                    not isinstance(v, (exp.Literal, exp.Boolean, exp.Null)) for v in node.expressions):
                reject()
            return self.expression(node.this, labels=labels).in_(
                [self.expression(v, labels=labels) for v in node.expressions])
        if kind in {"Count", "Sum", "Avg", "Min", "Max"}:
            # Count may carry parser metadata about a multi-argument distinct count;
            # only one expression is supported, never arbitrary function names.
            only(node, "this", "big_int")
            child = node.this
            f = {"Count": func.count, "Sum": func.sum, "Avg": func.avg,
                 "Min": func.min, "Max": func.max}[kind]
            if kind == "Count" and isinstance(child, exp.Star):
                only(child)
                return func.count()
            if isinstance(child, exp.Distinct):
                only(child, "expressions")
                if len(child.expressions) != 1:
                    reject()
                return f(distinct(self.expression(child.expressions[0], labels=labels)))
            return f(self.expression(child, labels=labels))
        if kind in {"Year", "Month", "Day"}:
            only(node, "this")
            return extract(kind.lower(), self.expression(node.this, labels=labels))
        if kind == "Extract":
            only(node, "this", "expression")
            unit = node.this.name.lower()
            if unit not in {"year", "month", "day", "hour", "minute", "second"}:
                reject("unsupported_date_part")
            return extract(unit, self.expression(node.expression, labels=labels))
        if kind == "Window":
            only(node, "this", "partition_by", "order", "over")
            if node.args.get("over") not in (None, "OVER"):
                reject()
            child = node.this
            name = type(child).__name__
            if name in {"RowNumber", "Rank", "DenseRank"}:
                only(child)
                f = {"RowNumber": func.row_number, "Rank": func.rank, "DenseRank": func.dense_rank}[name]()
                if not node.args.get("order"):
                    reject("window_order_required")
            elif name in {"Count", "Sum", "Avg", "Min", "Max"}:
                if isinstance(child.this, exp.Distinct):
                    reject("distinct_window_unsupported")
                f = self.expression(child)
            else:
                reject("unsupported_window")
            partition = [self.expression(v) for v in node.args.get("partition_by") or []]
            order = node.args.get("order")
            orders = []
            if order is not None:
                only(order, "expressions")
                orders = [self.ordered(v) for v in order.expressions]
            return f.over(partition_by=partition or None, order_by=orders or None)
        if kind == "Case":
            only(node, "ifs", "default")
            pairs = []
            for branch in node.args.get("ifs") or []:
                if not isinstance(branch, exp.If):
                    reject()
                only(branch, "this", "true")
                pairs.append((self.expression(branch.this, labels=labels),
                              self.expression(branch.args["true"], labels=labels)))
            if not pairs:
                reject()
            default = node.args.get("default")
            return case(*pairs, else_=self.expression(default, labels=labels) if default is not None else None)
        reject()

    def compile(self, tree, *, nested=False):
        if type(tree) is not exp.Select:
            reject("select_only")
        only(tree, "expressions", "from_", "from", "joins", "where", "group",
             "having", "order", "limit", "offset", "distinct", "with_", "with")
        if not nested:
            physical_tables(tree, self.grants)
            for name, query in cte_entries(tree):
                self.ctes[name] = self.nested(query).cte(quoted_name(name, True))
        from_node = tree.args.get("from_") or tree.args.get("from")
        if from_node is None:
            reject("source_required")
        only(from_node, "this")
        root = self.source(from_node.this)
        for join in tree.args.get("joins") or []:
            only(join, "this", "on", "side", "kind")
            side, kind = join.side, join.kind
            if side not in ("", "LEFT") or kind not in ("", "INNER", "OUTER") or (
                    kind == "OUTER" and side != "LEFT") or join.args.get("on") is None:
                reject("unsupported_join")
            right = self.source(join.this)
            root = root.join(right, self.expression(join.args["on"]), isouter=side == "LEFT")
        projections = []
        if not 1 <= len(tree.expressions) <= 30:
            reject("invalid_projection")
        for i, item in enumerate(tree.expressions):
            if isinstance(item, exp.Alias):
                only(item, "this", "alias")
                label = identifier(item.args["alias"])
                value = self.expression(item.this)
            elif isinstance(item, exp.Column):
                label = identifier(item.this)
                value = self.expression(item)
            else:
                label = f"value_{i+1}"
                value = self.expression(item)
            if label.casefold() in {n.casefold() for n in self.labels}:
                reject("duplicate_output_column")
            self.labels[label] = value
            projections.append(value.label(quoted_name(label, True)))
        stmt = select(*projections).select_from(root)
        if tree.args.get("distinct") is not None:
            only(tree.args["distinct"])
            stmt = stmt.distinct()
        for name in ("where", "having"):
            clause = tree.args.get(name)
            if clause is not None:
                only(clause, "this")
                stmt = getattr(stmt, name)(self.expression(clause.this, labels=name == "having"))
        group = tree.args.get("group")
        if group is not None:
            only(group, "expressions")
            if any(isinstance(v, exp.Literal) for v in group.expressions):
                reject("ordinal_group_unsupported")
            stmt = stmt.group_by(*(self.expression(v, labels=True) for v in group.expressions))
        order = tree.args.get("order")
        if order is not None:
            only(order, "expressions")
            for item in order.expressions:
                stmt = stmt.order_by(self.ordered(item, labels=True))
        limit = tree.args.get("limit")
        requested = None
        if limit is not None:
            only(limit, "expression")
            requested = uint(limit.expression)
        offset = tree.args.get("offset")
        if offset is not None:
            only(offset, "expression")
            amount = uint(offset.expression)
            if amount > 100000:
                reject("offset_too_large")
            stmt = stmt.offset(amount)
        if nested:
            if requested is not None:
                stmt = stmt.limit(requested)
            elif offset is not None:
                reject("nested_offset_requires_limit")
            return CompiledQuery(stmt, 0, 0, False)
        visible = min(requested, self.max_rows) if requested is not None else self.max_rows
        probe = visible if requested is not None and requested <= self.max_rows else visible + 1
        return CompiledQuery(stmt.limit(probe), visible, probe, requested is not None and requested > self.max_rows)
