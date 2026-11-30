"""Database access with the behaviour of the old Laravel app (PDO, mysql, strict => false).

Rows come back exactly as PDO (PHP 8.1+, emulated prepares) returns them, so JSON output is the same:
  integer columns -> int, FLOAT/DOUBLE -> float, NULL -> None,
  everything else (DECIMAL, DATE, DATETIME, TIME, text, "0000-00-00 00:00:00") -> the exact text.
Every request first sets sql_mode='NO_ENGINE_SUBSTITUTION', as Laravel does for strict => false,
so inserts that leave out NOT NULL columns behave the same.
"""
from __future__ import annotations

from mysql.connector.constants import FieldFlag, FieldType

from .. import db
from ..core import g

INT_TYPES = {FieldType.TINY, FieldType.SHORT, FieldType.LONG, FieldType.LONGLONG, FieldType.INT24, FieldType.YEAR}
FLOAT_TYPES = {FieldType.FLOAT, FieldType.DOUBLE}


def _conn():
    conn = db.get_conn()
    if not g.get("_legacy_mode"):
        cur = conn.cursor()
        cur.execute("SET SESSION sql_mode = 'NO_ENGINE_SUBSTITUTION'")
        cur.execute("SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci")  # config/database.php mysql connection
        cur.close()
        g._legacy_mode = True
    return conn


def _convert(value, type_code, flags):
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        text = bytes(value).decode("utf-8", "replace")
    else:
        text = str(value)
    if type_code in INT_TYPES:
        try:
            return int(text)
        except ValueError:
            return text
    if type_code in FLOAT_TYPES:
        try:
            return float(text)
        except ValueError:
            return text
    if type_code == FieldType.BIT:
        return text
    return text


def _rows(cur) -> list[dict]:
    desc = cur.description or []
    names = [d[0] for d in desc]
    out = []
    for raw_row in cur.fetchall():
        row = {}
        for name, d, v in zip(names, desc, raw_row):
            row[name] = _convert(v, d[1], d[7] if len(d) > 7 else 0)
        out.append(row)
    return out


STATE_TEXT = {
    "23000": "Integrity constraint violation", "42S02": "Base table or view not found", "42S22": "Column not found",
    "42000": "Syntax error or access violation", "HY000": "General error", "22007": "Invalid datetime format",
    "22001": "String data, right truncated", "22003": "Numeric value out of range",
    "21S01": "Insert value list does not match column list", "01000": "Warning", "22012": "Division by zero",
    "40001": "Serialization failure", "HY093": "Invalid parameter number", "08S01": "Communication link failure",
    "21000": "Cardinality violation", "22018": "Invalid character value for cast specification",
}


class QueryError(Exception):
    """Illuminate\\Database\\QueryException, with Laravel's message."""


def _query_error(exc, laravel_sql: str | None, params) -> QueryError:
    from ..core import current_app
    from .php import to_str
    state = getattr(exc, "sqlstate", None) or "HY000"
    errno = getattr(exc, "errno", 0)
    msg = getattr(exc, "msg", str(exc))
    sql = laravel_sql if laravel_sql is not None else None
    if sql is None:
        return QueryError(f"SQLSTATE[{state}]: {STATE_TEXT.get(state, 'General error')}: {errno} {msg}")
    parts = sql.split("?")
    values = list(params or [])
    text = parts[0]
    for seg in parts[1:]:
        value = values.pop(0) if values else None
        text += ("?" if value is None else to_str(value)) + seg
    cfg = current_app.config["KS"]["database"]
    return QueryError(f"SQLSTATE[{state}]: {STATE_TEXT.get(state, 'General error')}: {errno} {msg} "
                      f"(Connection: mysql, Host: {cfg['host']}, Port: {cfg['port']}, Database: {cfg['name']}, SQL: {text})")


def select(sql: str, params=None, laravel_sql: str | None = None) -> list[dict]:
    """DB::select / ->get(): a list of rows."""
    import mysql.connector
    cur = _conn().cursor(raw=True, buffered=True)
    try:
        cur.execute(sql, params or ())
        rows = _rows(cur)
        doubles = [d[0] for d in (cur.description or []) if d[1] == FieldType.DOUBLE]
        if rows and doubles:
            _exact_doubles(rows, doubles, sql, params, laravel_sql)
        return rows
    except mysql.connector.Error as exc:
        raise _query_error(exc, laravel_sql, params) from exc
    finally:
        cur.close()


def _exact_doubles(rows, names, sql, params, laravel_sql) -> None:
    """The text protocol rounds DOUBLE values to 15 digits; PDO (native prepared statements) gets them
    exactly. The statement is prepared and run once more, for the DOUBLE columns only."""
    text = laravel_sql if laravel_sql is not None else (sql.replace("%s", "?").replace("%%", "%") if params else sql)
    cur = _conn().cursor(prepared=True)
    try:
        cur.execute(text, tuple(params or ()))
        order = [d[0] for d in cur.description or []]
        exact = cur.fetchall()
    finally:
        cur.close()
    if len(exact) != len(rows):
        return
    where = {n: len(order) - 1 - order[::-1].index(n) for n in names}
    for row, values in zip(rows, exact):
        for n, i in where.items():
            value = values[i]
            # the same number, only with more digits (equal rows may come in another order)
            if isinstance(value, float) and isinstance(row[n], float) and abs(value - row[n]) <= 1e-13 * max(1.0, abs(value)):
                row[n] = value


def first(sql: str, params=None) -> dict | None:
    rows = select(sql, params)
    return rows[0] if rows else None


def value(sql: str, params=None, default=None):
    row = first(sql, params)
    if not row:
        return default
    return next(iter(row.values()))


def statement(sql: str, params=None, laravel_sql: str | None = None) -> tuple[int, int]:
    """INSERT / UPDATE / DELETE. Returns (affected rows, last insert id)."""
    import mysql.connector
    cur = _conn().cursor()
    try:
        cur.execute(sql, params or ())
        return cur.rowcount, cur.lastrowid
    except mysql.connector.Error as exc:
        raise _query_error(exc, laravel_sql, params) from exc
    finally:
        cur.close()


def insert(table: str, data: dict) -> int:
    """DB::table(t)->insertGetId(data). Returns the new id."""
    cols = ", ".join(f"`{c}`" for c in data)
    marks = ", ".join(["%s"] * len(data))
    _, new_id = statement(f"INSERT INTO `{table}` ({cols}) VALUES ({marks})", [_param(v) for v in data.values()])
    return new_id


def insert_many(table: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = list(rows[0])
    sql = f"INSERT INTO `{table}` ({', '.join(f'`{c}`' for c in cols)}) VALUES " + \
        ", ".join("(" + ", ".join(["%s"] * len(cols)) + ")" for _ in rows)
    params = [_param(r.get(c)) for r in rows for c in cols]
    affected, _ = statement(sql, params)
    return affected


def update(table: str, data: dict, where: str, params=()) -> int:
    """DB::table(t)->where(...)->update(data). Returns the number of changed rows."""
    sets = ", ".join(f"`{c}` = %s" for c in data)
    affected, _ = statement(f"UPDATE `{table}` SET {sets} WHERE {where}", [_param(v) for v in data.values()] + list(params))
    return affected


def delete(table: str, where: str, params=()) -> int:
    affected, _ = statement(f"DELETE FROM `{table}` WHERE {where}", list(params))
    return affected


def _param(v):
    """PHP values as PDO binds them: true/false -> 1/0, floats as written by PHP."""
    if v is True:
        return 1
    if v is False:
        return 0
    if isinstance(v, (list, dict)):
        from . import phpjson
        return phpjson.dumps(v)
    return v


def in_marks(values) -> str:
    return ", ".join(["%s"] * max(1, len(values)))


def begin():
    _conn().start_transaction()


def commit():
    _conn().commit()


def rollback():
    try:
        _conn().rollback()
    except Exception:  # noqa: BLE001
        pass
