"""Laravel's query builder (DB::table(...)) for MySQL: the same fluent calls compile to the same SQL text,
so results, ordering and even error messages match the old app.

    rows = table("menu as M").join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
        .select("M.item_id as menu_id", raw("concat(...) as image")).where("M.active", 1).get()
"""
from __future__ import annotations

import re

from . import ldb


class Raw:
    """DB::raw(): inserted as written."""

    def __init__(self, sql: str, bindings=()):
        self.sql = sql
        self.bindings = list(bindings)

    def __str__(self):
        return self.sql


def raw(sql: str, bindings=()) -> Raw:
    return Raw(sql, bindings)


def wrap(value) -> str:
    if isinstance(value, Raw):
        return value.sql
    value = str(value)
    m = re.search(r"\s+as\s+", value, re.I)
    if m:
        left, alias = value[:m.start()], value[m.end():]
        return f"{wrap(left)} as `{alias.strip()}`"
    return ".".join(seg if seg == "*" else f"`{seg}`" for seg in value.split("."))


def wrap_table(value) -> str:
    return wrap(value)


OPERATORS = {"=", "<", ">", "<=", ">=", "<>", "!=", "<=>", "like", "like binary", "not like", "ilike", "&", "|", "^",
             "<<", ">>", "rlike", "not rlike", "regexp", "not regexp", "sounds like"}
_UNSET = object()


class Builder:
    def __init__(self, table):
        self.from_ = table
        self.columns: list = []
        self.distinct_ = False
        self.joins: list = []
        self.wheres: list = []
        self.groups: list = []
        self.havings: list = []
        self.orders: list = []
        self.limit_ = None
        self.offset_ = None

    # ------------------------------------------------------------------------ building ---
    def select(self, *columns):
        cols = []
        for c in columns:
            cols.extend(c if isinstance(c, (list, tuple)) else [c])
        self.columns = cols or ["*"]
        return self

    def addSelect(self, *columns):  # noqa: N802
        for c in columns:
            self.columns.extend(c if isinstance(c, (list, tuple)) else [c])
        return self

    def selectRaw(self, sql: str, bindings=()):  # noqa: N802
        self.columns.append(Raw(sql, bindings))
        return self

    def distinct(self):
        self.distinct_ = True
        return self

    def join(self, table, first, operator=None, second=None, kind="inner"):
        if operator is not None and second is None:
            operator, second = "=", operator
        self.joins.append((kind, table, first, operator, second))
        return self

    def leftJoin(self, table, first, operator=None, second=None):  # noqa: N802
        return self.join(table, first, operator, second, "left")

    def rightJoin(self, table, first, operator=None, second=None):  # noqa: N802
        return self.join(table, first, operator, second, "right")

    def where(self, column, operator=_UNSET, value=_UNSET, boolean="and"):
        """->where($col, $value) / ->where($col, $op, $value) / ->where(closure) / ->where([...])"""
        if callable(column) and not isinstance(column, (str, Raw)):
            nested = Builder(self.from_)
            column(nested)
            if nested.wheres:
                self.wheres.append(("nested", nested, boolean))
            return self
        if isinstance(column, dict):
            for k, v in column.items():
                self.where(k, "=", v, boolean)
            return self
        if value is _UNSET:
            operator, value = "=", (None if operator is _UNSET else operator)
        elif not isinstance(operator, str) or operator.lower() not in OPERATORS:
            operator, value = "=", operator  # an invalid operator is taken as the value, like Laravel
        if value is None:
            return self.whereNull(column, boolean, not_=operator in ("!=", "<>"))
        self.wheres.append(("basic", column, operator, value, boolean))
        return self

    def orWhere(self, column, operator=_UNSET, value=_UNSET):  # noqa: N802
        return self.where(column, operator, value, "or")

    def whereNull(self, column, boolean="and", not_=False):  # noqa: N802
        self.wheres.append(("null", column, not_, boolean))
        return self

    def whereNotNull(self, column, boolean="and"):  # noqa: N802
        return self.whereNull(column, boolean, True)

    def orWhereNull(self, column):  # noqa: N802
        return self.whereNull(column, "or")

    def whereIn(self, column, values, boolean="and", not_=False):  # noqa: N802
        values = list(values.values()) if isinstance(values, dict) else list(values or [])
        self.wheres.append(("in", column, values, not_, boolean))
        return self

    def whereNotIn(self, column, values, boolean="and"):  # noqa: N802
        return self.whereIn(column, values, boolean, True)

    def orWhereIn(self, column, values):  # noqa: N802
        return self.whereIn(column, values, "or")

    def whereBetween(self, column, values, boolean="and", not_=False):  # noqa: N802
        self.wheres.append(("between", column, list(values)[:2], not_, boolean))
        return self

    def whereDate(self, column, operator, value=None, boolean="and"):  # noqa: N802
        return self._where_func("date", column, operator, value, boolean)

    def whereMonth(self, column, operator, value=None, boolean="and"):  # noqa: N802
        return self._where_func("month", column, operator, value, boolean)

    def whereYear(self, column, operator, value=None, boolean="and"):  # noqa: N802
        return self._where_func("year", column, operator, value, boolean)

    def whereDay(self, column, operator, value=None, boolean="and"):  # noqa: N802
        return self._where_func("day", column, operator, value, boolean)

    def whereTime(self, column, operator, value=None, boolean="and"):  # noqa: N802
        return self._where_func("time", column, operator, value, boolean)

    def _where_func(self, func, column, operator, value, boolean):
        if value is None:
            operator, value = "=", operator
        if func in ("month", "day") and not isinstance(value, Raw) and not hasattr(value, "strftime"):
            from .php import to_number
            try:
                num = to_number(value)
            except Exception:  # noqa: BLE001
                num = 0
            value = "%02d" % int(num if isinstance(num, (int, float)) else 0)
        if hasattr(value, "strftime"):
            value = value.strftime({"date": "%Y-%m-%d", "time": "%H:%M:%S"}.get(func, "%Y-%m-%d"))
        self.wheres.append(("func", func, column, operator, value, boolean))
        return self

    def whereColumn(self, first, operator, second=None, boolean="and"):  # noqa: N802
        if second is None:
            operator, second = "=", operator
        self.wheres.append(("column", first, operator, second, boolean))
        return self

    def whereRaw(self, sql, bindings=(), boolean="and"):  # noqa: N802
        self.wheres.append(("raw", sql, list(bindings), boolean))
        return self

    def orWhereRaw(self, sql, bindings=()):  # noqa: N802
        return self.whereRaw(sql, bindings, "or")

    def when(self, condition, fn):
        if condition:
            fn(self)
        return self

    def groupBy(self, *columns):  # noqa: N802
        self.groups.extend(columns)
        return self

    def having(self, column, operator, value=None, boolean="and"):
        if value is None:
            operator, value = "=", operator
        self.havings.append(("basic", column, operator, value, boolean))
        return self

    def havingRaw(self, sql, bindings=()):  # noqa: N802
        self.havings.append(("raw", sql, list(bindings), "and"))
        return self

    def orderBy(self, column, direction="asc"):  # noqa: N802
        direction = str(direction).lower()
        if direction not in ("asc", "desc"):
            from .php import PhpFatal
            raise PhpFatal('Order direction must be "asc" or "desc".', "InvalidArgumentException")
        self.orders.append((column, direction))
        return self

    def orderByDesc(self, column):  # noqa: N802
        return self.orderBy(column, "desc")

    def orderByRaw(self, sql, bindings=()):  # noqa: N802
        self.orders.append((Raw(sql, bindings), "__raw__"))
        return self

    def latest(self, column="created_at"):
        return self.orderBy(column, "desc")

    def oldest(self, column="created_at"):
        return self.orderBy(column, "asc")

    def limit(self, n):
        self.limit_ = int(n) if n is not None and int(n) >= 0 else None
        return self

    take = limit

    def offset(self, n):
        self.offset_ = max(0, int(n))
        return self

    skip = offset

    # ----------------------------------------------------------------------- compiling ---
    def _compile_wheres(self, wheres) -> tuple[str, list]:
        parts, bindings = [], []
        for w in wheres:
            kind, boolean = w[0], w[-1]
            if kind == "basic":
                _, col, op, val, _ = w
                if isinstance(val, Raw):
                    sql = f"{wrap(col)} {op} {val.sql}"
                    bindings += val.bindings
                else:
                    sql = f"{wrap(col)} {op} ?"
                    bindings.append(val)
            elif kind == "null":
                _, col, not_, _ = w
                sql = f"{wrap(col)} is {'not ' if not_ else ''}null"
            elif kind == "in":
                _, col, values, not_, _ = w
                if not values:
                    sql = "1 = 1" if not_ else "0 = 1"
                else:
                    sql = f"{wrap(col)} {'not in' if not_ else 'in'} ({', '.join(['?'] * len(values))})"
                    bindings += values
            elif kind == "between":
                _, col, values, not_, _ = w
                sql = f"{wrap(col)} {'not between' if not_ else 'between'} ? and ?"
                bindings += values
            elif kind == "func":
                _, func, col, op, val, _ = w
                sql = f"{func}({wrap(col)}) {op} ?"
                bindings.append(val)
            elif kind == "column":
                _, first, op, second, _ = w
                sql = f"{wrap(first)} {op} {wrap(second)}"
            elif kind == "raw":
                _, rsql, rb, _ = w
                sql = rsql
                bindings += rb
            elif kind == "nested":
                inner_sql, inner_b = w[1]._compile_wheres(w[1].wheres)
                sql = f"({inner_sql})"
                bindings += inner_b
            else:
                continue
            parts.append(sql if not parts else f"{boolean} {sql}")
        return " ".join(parts), bindings

    def _from_sql(self) -> tuple[str, list]:
        bindings: list = []
        if isinstance(self.from_, Builder):
            sub_sql, sub_b = self.from_.to_sql()
            sql = f"from ({sub_sql}) as ``"
            bindings += sub_b
        else:
            sql = f"from {wrap_table(self.from_)}"
        for kind, table, first, op, second in self.joins:
            if callable(first):
                clause = _JoinClause()
                first(clause)
                on_sql, on_b = clause.compile()
                sql += f" {kind} join {wrap_table(table)} on {on_sql}"
                bindings += on_b
            else:
                sql += f" {kind} join {wrap_table(table)} on {wrap(first)} {op} {wrap(second)}"
        return sql, bindings

    def _tail(self) -> tuple[str, list]:
        sql, bindings = "", []
        if self.wheres:
            wsql, wb = self._compile_wheres(self.wheres)
            sql += f" where {wsql}"
            bindings += wb
        if self.groups:
            sql += " group by " + ", ".join(wrap(g) for g in self.groups)
        if self.havings:
            hparts = []
            for h in self.havings:
                if h[0] == "raw":
                    hparts.append(h[1] if not hparts else f"{h[3]} {h[1]}")
                    bindings += h[2]
                else:
                    _, col, op, val, boolean = h
                    piece = f"{wrap(col)} {op} ?"
                    hparts.append(piece if not hparts else f"{boolean} {piece}")
                    bindings.append(val)
            sql += " having " + " ".join(hparts)
        if self.orders:
            sql += " order by " + ", ".join(c.sql if d == "__raw__" else f"{wrap(c)} {d}" for c, d in self.orders)
            for c, _ in self.orders:
                if isinstance(c, Raw):
                    bindings += c.bindings
        if self.limit_ is not None:
            sql += f" limit {self.limit_}"
        if self.offset_ is not None:
            sql += f" offset {self.offset_}"
        return sql, bindings

    def to_sql(self, columns=None) -> tuple[str, list]:
        cols = columns or self.columns or ["*"]
        col_sql, col_b = [], []
        for c in cols:
            col_sql.append(wrap(c))
            if isinstance(c, Raw):
                col_b += c.bindings
        sql = "select " + ("distinct " if self.distinct_ else "") + ", ".join(col_sql)
        from_sql, from_b = self._from_sql()
        tail, tail_b = self._tail()
        return f"{sql} {from_sql}{tail}", col_b + from_b + tail_b

    # ------------------------------------------------------------------------- running ---
    def get(self) -> list[dict]:
        sql, b = self.to_sql()
        return run_select(sql, b)

    def first(self, *columns) -> dict | None:
        if columns:
            self.select(*columns)
        saved = self.limit_
        self.limit_ = 1
        rows = self.get()
        self.limit_ = saved
        return rows[0] if rows else None

    def find(self, id_, key="id"):
        return self.where(key, "=", id_).first()

    def value(self, column):
        row = self.first(column)
        if not row:
            return None
        name = re.split(r"\s+as\s+", str(column), flags=re.I)[-1].split(".")[-1]
        return row.get(name, next(iter(row.values())))

    def pluck(self, column, key=None):
        cols = [column] + ([key] if key else [])
        sql, b = self.to_sql(cols)
        rows = run_select(sql, b)
        cname = re.split(r"\s+as\s+", str(column), flags=re.I)[-1].split(".")[-1]
        if key:
            kname = re.split(r"\s+as\s+", str(key), flags=re.I)[-1].split(".")[-1]
            return {r[kname]: r[cname] for r in rows}
        return [r[cname] for r in rows]

    def _aggregate(self, func: str, column="*"):
        """Laravel's aggregate(): the same query with the columns replaced (orders and limits kept);
        with a HAVING the whole query becomes a subquery."""
        col = "*" if column == "*" else wrap(column)
        if self.havings:
            inner, b = self.to_sql()
            sql = f"select {func}({col}) as aggregate from ({inner}) as `temp_table`"
        else:
            sql, b = self.to_sql([Raw(f"{func}({col}) as aggregate")])
        rows = run_select(sql, b)
        return rows[0]["aggregate"] if rows else None

    def count(self, column="*") -> int:
        return int(self._aggregate("count", column) or 0)

    def sum(self, column):
        value = self._aggregate("sum", column)
        return 0 if value in (None, "", "0", 0) else value  # $result ?: 0

    def max(self, column):
        return self._aggregate("max", column)

    def min(self, column):
        return self._aggregate("min", column)

    def avg(self, column):
        return self._aggregate("avg", column)

    def exists(self) -> bool:
        sql, b = self.to_sql()
        rows = run_select(f"select exists({sql}) as `exists`", b)
        return bool(rows and rows[0]["exists"])

    def insert(self, values) -> bool:
        if not values:
            return True
        if isinstance(values, (list, tuple)):
            if not values:
                return True
            rows = [dict(sorted(v.items())) for v in values]
        else:
            rows = [values]
        cols = list(rows[0])
        sql = f"insert into {wrap_table(self.from_)} ({', '.join(wrap(c) for c in cols)}) values " + \
            ", ".join("(" + ", ".join(_value_sql(r.get(c)) for c in cols) + ")" for r in rows)
        bindings = [r.get(c) for r in rows for c in cols if not isinstance(r.get(c), Raw)]
        run_statement(sql, bindings)
        return True

    def insertGetId(self, values: dict) -> int:  # noqa: N802
        cols = list(values)
        sql = f"insert into {wrap_table(self.from_)} ({', '.join(wrap(c) for c in cols)}) values (" + \
            ", ".join(_value_sql(values[c]) for c in cols) + ")"
        _, new_id = run_statement(sql, [v for v in values.values() if not isinstance(v, Raw)])
        return new_id

    def update(self, values: dict) -> int:
        sets = ", ".join(f"{wrap(c)} = {_value_sql(v)}" for c, v in values.items())
        b = [v for v in values.values() if not isinstance(v, Raw)]
        table = wrap_table(self.from_)
        join_sql = ""
        for kind, jtable, first, op, second in self.joins:
            join_sql += f" {kind} join {wrap_table(jtable)} on {wrap(first)} {op} {wrap(second)}"
        sql = f"update {table}{join_sql} set {sets}"
        if self.wheres:
            wsql, wb = self._compile_wheres(self.wheres)
            sql += f" where {wsql}"
            b += wb
        if self.orders and not self.joins:
            sql += " order by " + ", ".join(f"{wrap(c)} {d}" for c, d in self.orders)
        if self.limit_ is not None and not self.joins:
            sql += f" limit {self.limit_}"
        affected, _ = run_statement(sql, b)
        return affected

    def updateOrInsert(self, attributes: dict, values: dict) -> bool:  # noqa: N802
        self.where(lambda q: [q.where(k, "=", v) for k, v in attributes.items()])
        if not self.exists():
            return Builder(self.from_).insert({**attributes, **values})
        if not values:
            return True
        return bool(self.limit(1).update(values))

    def increment(self, column, amount=1, extra=None):
        values = {column: Raw(f"{wrap(column)} + {amount}")}
        values.update(extra or {})
        return self.update(values)

    def decrement(self, column, amount=1, extra=None):
        values = {column: Raw(f"{wrap(column)} - {amount}")}
        values.update(extra or {})
        return self.update(values)

    def delete(self, id_=None) -> int:
        if id_ is not None:
            self.where(f"{_alias_or_table(self.from_)}.id", "=", id_)
        if self.joins:
            alias = _alias_or_table(self.from_)
            from_sql, fb = self._from_sql()
            wsql, wb = self._compile_wheres(self.wheres) if self.wheres else ("", [])
            sql = f"delete {wrap(alias)} {from_sql}" + (f" where {wsql}" if wsql else "")
            b = fb + wb
        else:
            sql = f"delete from {wrap_table(self.from_)}"
            b = []
            if self.wheres:
                wsql, wb = self._compile_wheres(self.wheres)
                sql += f" where {wsql}"
                b += wb
            if self.orders:
                sql += " order by " + ", ".join(f"{wrap(c)} {d}" for c, d in self.orders)
            if self.limit_ is not None:
                sql += f" limit {self.limit_}"
        affected, _ = run_statement(sql, b)
        return affected


class _JoinClause(Builder):
    def __init__(self):
        super().__init__("")
        self.ons: list = []

    def on(self, first, operator, second=None, boolean="and"):
        if second is None:
            operator, second = "=", operator
        self.wheres.append(("column", first, operator, second, boolean))
        return self

    def orOn(self, first, operator, second=None):  # noqa: N802
        return self.on(first, operator, second, "or")

    def compile(self):
        return self._compile_wheres(self.wheres)


def _alias_or_table(table) -> str:
    m = re.search(r"\s+as\s+", str(table), re.I)
    return str(table)[m.end():].strip() if m else str(table)


def _value_sql(value) -> str:
    return value.sql if isinstance(value, Raw) else "?"


def table(name) -> Builder:
    """DB::table($name)"""
    return Builder(name)


def select(sql: str, bindings=()) -> list[dict]:
    """DB::select($sql, $bindings)"""
    return run_select(sql, list(bindings))


def statement(sql: str, bindings=()):
    return run_statement(sql, list(bindings))


# ------------------------------------------------------------------------------- execution ---

def _to_pyformat(sql: str, bindings: list) -> str:
    # the driver replaces only "%s" and leaves every other "%" as it is, so "%" is not doubled
    return sql.replace("?", "%s") if bindings else sql


def run_select(sql: str, bindings: list) -> list[dict]:
    return ldb.select(_to_pyformat(sql, bindings), [ldb._param(v) for v in bindings], laravel_sql=sql)


def run_statement(sql: str, bindings: list):
    return ldb.statement(_to_pyformat(sql, bindings), [ldb._param(v) for v in bindings], laravel_sql=sql)
