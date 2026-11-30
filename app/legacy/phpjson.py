"""JSON exactly as PHP's json_encode($value) writes it (the default flags Laravel uses):

* "/" is written as "\\/", every non-ASCII character as \\uXXXX (lower-case hex, surrogate pairs)
* floats use PHP's shortest form with serialize_precision = -1: 12.0 -> 12, 0.1 + 0.2 ->
  0.30000000000000004, 1e20 -> 1.0e+20, 1.5e-7 -> 1.5e-7
* no spaces; dict key order is kept (PHP arrays keep insertion order)
* a list is a JSON array, a dict a JSON object; an empty dict is written as [] like an empty PHP array,
  unless it is a PhpObject (stdClass), which is written as {}

Decimal values are written as strings (PDO returns DECIMAL columns as strings).
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal


class PhpObject(dict):
    """A dict that PHP would hold as an object (stdClass): an empty one is {} not []."""


_UNESCAPED_SLASHES = False


def _string(value: str) -> str:
    # PHP escapes "/" (unless JSON_UNESCAPED_SLASHES) and leaves DEL (0x7f) as it is
    text = json.dumps(value, ensure_ascii=True).replace("\\u007f", "\x7f")
    return text if _UNESCAPED_SLASHES else text.replace("/", "\\/")


def dumps_pretty(value, unescaped_slashes: bool = True) -> str:
    """json_encode($value, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES) - Laravel's debug error pages."""
    global _UNESCAPED_SLASHES
    old = _UNESCAPED_SLASHES
    _UNESCAPED_SLASHES = unescaped_slashes
    try:
        out: list[str] = []
        _write_pretty(value, out, 0)
        return "".join(out)
    finally:
        _UNESCAPED_SLASHES = old


def _write_pretty(value, out: list, level: int) -> None:
    pad, inner = "    " * level, "    " * (level + 1)
    if isinstance(value, dict) and value and not _is_list_like(value):
        out.append("{\n")
        for i, (k, v) in enumerate(value.items()):
            out.append(f"{inner}{_string(str(k))}: ")
            _write_pretty(v, out, level + 1)
            out.append(",\n" if i < len(value) - 1 else "\n")
        out.append(pad + "}")
    elif isinstance(value, (list, tuple)) or (isinstance(value, dict) and value and _is_list_like(value)):
        items = list(value.values()) if isinstance(value, dict) else list(value)
        if not items:
            out.append("[]")
            return
        out.append("[\n")
        for i, v in enumerate(items):
            out.append(inner)
            _write_pretty(v, out, level + 1)
            out.append(",\n" if i < len(items) - 1 else "\n")
        out.append(pad + "]")
    else:
        _write(value, out)


def php_float(value: float) -> str:
    if math.isnan(value) or math.isinf(value):
        raise ValueError("PHP cannot JSON-encode NAN or INF")
    if value == 0:
        return "-0.0" if math.copysign(1, value) < 0 else "0"
    sign = "-" if value < 0 else ""
    digits_tuple = Decimal(repr(abs(value))).normalize().as_tuple()
    digits = "".join(map(str, digits_tuple.digits))
    exponent = digits_tuple.exponent
    decpt = len(digits) + exponent  # position of the decimal point
    if decpt < -3 or decpt > 15 + 2:  # zend_gcvt with precision 17: exponential form
        mantissa = digits[0] + "." + (digits[1:] or "0")
        exp = decpt - 1
        return f"{sign}{mantissa}e{'+' if exp >= 0 else '-'}{abs(exp)}"
    if decpt <= 0:
        return f"{sign}0.{'0' * (-decpt)}{digits}"
    if decpt >= len(digits):
        return f"{sign}{digits}{'0' * (decpt - len(digits))}"
    return f"{sign}{digits[:decpt]}.{digits[decpt:]}"


def dumps(value) -> str:
    out: list[str] = []
    _write(value, out)
    return "".join(out)


def _write(value, out: list) -> None:
    if value is None:
        out.append("null")
    elif value is True:
        out.append("true")
    elif value is False:
        out.append("false")
    elif isinstance(value, int):
        out.append(str(value))
    elif isinstance(value, float):
        out.append(php_float(value))
    elif isinstance(value, str):
        out.append(_string(value))
    elif isinstance(value, Decimal):
        out.append(_string(str(value)))
    elif isinstance(value, datetime):
        out.append(_string(value.strftime("%Y-%m-%d %H:%M:%S")))
    elif isinstance(value, date):
        out.append(_string(value.isoformat()))
    elif isinstance(value, (time, timedelta)):
        out.append(_string(_time_text(value)))
    elif isinstance(value, (bytes, bytearray)):
        out.append(_string(bytes(value).decode("utf-8", "replace")))
    elif isinstance(value, dict):
        if not value and not isinstance(value, PhpObject):
            out.append("[]")
            return
        if _is_list_like(value):
            _write(list(value.values()), out)
            return
        out.append("{")
        first = True
        for k, v in value.items():
            if not first:
                out.append(",")
            first = False
            out.append(_string(str(k) if not isinstance(k, bool) else str(int(k))))
            out.append(":")
            _write(v, out)
        out.append("}")
    elif isinstance(value, (list, tuple)):
        out.append("[")
        for i, v in enumerate(value):
            if i:
                out.append(",")
            _write(v, out)
        out.append("]")
    elif hasattr(value, "to_php"):
        _write(value.to_php(), out)
    else:
        raise TypeError(f"Cannot JSON-encode {type(value).__name__}")


def _is_list_like(d: dict) -> bool:
    """A PHP array with keys 0..n-1 in order is a JSON list."""
    if isinstance(d, PhpObject):
        return False
    for i, k in enumerate(d):
        if not isinstance(k, int) or isinstance(k, bool) or k != i:
            return False
    return True


def _time_text(value) -> str:
    if isinstance(value, time):
        return value.strftime("%H:%M:%S")
    total = int(value.total_seconds())
    sign = "-" if total < 0 else ""
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def time_text(value) -> str:
    return _time_text(value)
