"""Laravel's Validator for the rules the old controllers use, with the exact English messages
(lang/en/validation.php of the old app, copied to validation_messages.json).

    v = validate(request.all(), {"customer_mobile_no": ["required", "numeric", "digits:10"]})
    if v.fails(): v.first()  ->  "The customer mobile no must be 10 digits."

As in Laravel: rules of one attribute run in order; when the value is missing or empty only
"implicit" rules (required...) run; errors()->first() is the first message of the first attribute.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from ..utils import now
from . import ldb
from .kernel import blank, data_get

MESSAGES = json.loads((Path(__file__).with_name("validation_messages.json")).read_text(encoding="utf-8"))
IMPLICIT = {"required", "required_if", "required_with", "required_without", "accepted", "present", "filled"}
NUMERIC_RX = re.compile(r"^[ \t\n\r\v\f]*[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?[ \t\n\r\v\f]*$")
IMAGE_MIMES = {"image/jpeg", "image/png", "image/gif", "image/bmp", "image/svg+xml", "image/webp", "image/x-ms-bmp"}
IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "bmp", "svg", "webp"}


def is_numeric(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    return isinstance(value, str) and bool(NUMERIC_RX.match(value))


def display(attribute: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", attribute).lower().replace("_", " ") if not attribute.islower() \
        else attribute.replace("_", " ")


def _is_file(value) -> bool:
    return hasattr(value, "filename") and hasattr(value, "stream")


def _size(value, rules: list[str]):
    names = [r.split(":")[0] for r in rules]
    if ("numeric" in names or "integer" in names) and is_numeric(value):
        return float(value), "numeric"
    if isinstance(value, list):
        return len(value), "array"
    if _is_file(value):
        pos = value.stream.tell()
        value.stream.seek(0, 2)
        size = value.stream.tell() / 1024
        value.stream.seek(pos)
        return size, "file"
    return len(str(value)), "string"


def _parse_date(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.lower() in ("today", "now", "tomorrow", "yesterday"):
        moment = now()
        if text.lower() == "now":
            return moment.replace(tzinfo=None)
        days = {"today": 0, "tomorrow": 1, "yesterday": -1}[text.lower()]
        return datetime(moment.year, moment.month, moment.day) + timedelta(days=days)
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
                "%d-%m-%Y", "%d-%m-%Y %H:%M:%S", "%m/%d/%Y", "%Y/%m/%d", "%d.%m.%Y", "%Y-%m-%dT%H:%M:%S.%fZ",
                "%Y-%m-%dT%H:%M:%SZ", "%H:%M", "%H:%M:%S", "%d %B %Y", "%d %b %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


PHP_DATE = {"Y": "%Y", "m": "%m", "d": "%d", "H": "%H", "i": "%M", "s": "%S", "y": "%y", "D": "%a", "M": "%b",
            "j": "%d", "n": "%m", "G": "%H", "A": "%p", "a": "%p", "h": "%I", "g": "%I", "l": "%A", "F": "%B"}


def _php_format(fmt: str) -> str:
    return "".join(PHP_DATE.get(ch, ch.replace("%", "%%")) for ch in fmt)


class Validator:
    def __init__(self, data: dict, rules: dict, messages: dict | None = None):
        self.data = data
        self.rules = {k: (v.split("|") if isinstance(v, str) else list(v or ())) for k, v in rules.items()}
        self.custom = messages or {}
        self.errors: dict[str, list[str]] = {}
        self._run()

    def fails(self) -> bool:
        return bool(self.errors)

    def passes(self) -> bool:
        return not self.errors

    def first(self) -> str:
        for msgs in self.errors.values():
            if msgs:
                return msgs[0]
        return ""

    def messages(self) -> dict:
        return dict(self.errors)

    def validated(self) -> dict:
        return {k: data_get(self.data, k) for k in self.rules if data_get(self.data, k, None) is not None}

    # --------------------------------------------------------------------------------------------
    def _run(self) -> None:
        # wildcard rules are expanded and put at the end, like Laravel's explodeWildcardRules()
        for attribute, rules in self.rules.items():
            if "*" not in attribute:
                self._validate_attribute(attribute, rules, attribute)
        for attribute, rules in self.rules.items():
            if "*" in attribute:
                for concrete in self._expand(attribute):
                    self._validate_attribute(concrete, rules, attribute)

    def _expand(self, pattern: str) -> list[str]:
        parts = pattern.split(".")
        results = [""]
        for part in parts:
            nxt = []
            for prefix in results:
                if part == "*":
                    node = data_get(self.data, prefix[:-1], None) if prefix else self.data
                    if isinstance(node, list):
                        nxt.extend(f"{prefix}{i}." for i in range(len(node)))
                    elif isinstance(node, dict):
                        nxt.extend(f"{prefix}{k}." for k in node)
                else:
                    nxt.append(f"{prefix}{part}.")
            results = nxt
        return [r[:-1] for r in results]

    def _validate_attribute(self, attribute: str, rules: list[str], rule_key: str) -> None:
        value = data_get(self.data, attribute, None)
        nullable = "nullable" in rules
        for rule in rules:
            if not isinstance(rule, str):
                continue
            name, _, param_text = rule.partition(":")
            if name in ("nullable", "sometimes", "bail"):
                continue
            params = param_text.split(",") if param_text else []
            present = data_get(self.data, attribute, _MISSING) is not _MISSING
            if name not in IMPLICIT:
                # Laravel: skipped when the key is missing or holds an empty string; a present null still runs
                if not present or (isinstance(value, str) and value.strip() == ""):
                    continue
                if nullable and value is None:
                    continue
            if name in ("exists", "unique") and attribute in self.errors:
                continue  # Laravel does not query for a value that already failed
            if "sometimes" in rules and not present:
                continue
            ok = getattr(self, f"_v_{name}", None) if name else None
            if ok is None:
                if name == "0":  # an unknown rule: Validator::__call()
                    from .php import PhpException
                    raise PhpException("Method Illuminate\\Validation\\Validator::validate0 does not exist.",
                                       "BadMethodCallException")
                continue
            if not ok(attribute, value, params, rules):
                self._add(attribute, rule_key, name, params, rules, value)
                if name == "required" or "bail" in rules:
                    break

    def _add(self, attribute, rule_key, name, params, rules, value) -> None:
        custom = self.custom.get(f"{rule_key}.{name}") or self.custom.get(f"{attribute}.{name}") or self.custom.get(name)
        message = custom or MESSAGES.get(name) or f"validation.{name}"
        if isinstance(message, dict):
            _size_value, kind = _size(value, rules) if value is not None else (0, "string")
            message = message.get(kind, "")
        # attributes of "x.*" rules are shown as they are
        repl = {":attribute": attribute if "*" in rule_key else display(attribute)}
        if name in ("digits",):
            repl[":digits"] = params[0]
        if name in ("min", "max", "size", "between", "digits_between"):
            if name == "size":
                repl[":size"] = params[0]
            elif name in ("between", "digits_between"):
                repl[":min"], repl[":max"] = params[0], params[1]
            else:
                repl[f":{name}"] = params[0]
        if name == "date_format":
            repl[":format"] = params[0]
        if name == "mimes":
            repl[":values"] = ", ".join(params)
        if name == "required_if":
            repl[":other"] = display(params[0])
            repl[":value"] = str(data_get(self.data, params[0], ""))
        if name in ("same", "different"):
            repl[":other"] = display(params[0])
        if name in ("after", "after_or_equal", "before", "before_or_equal"):
            other = params[0]
            repl[":date"] = display(other) if other in self.data else other
        if name == "in":
            repl[":values"] = ", ".join(params)
        for k in sorted(repl, key=len, reverse=True):
            message = message.replace(k, repl[k])
        self.errors.setdefault(attribute, []).append(message)

    # ------------------------------------------------------------------------------- rules ---
    def _v_required(self, attribute, value, params, rules):
        if _is_file(value):
            return bool(value.filename)
        return not blank(value)

    def _v_required_if(self, attribute, value, params, rules):
        other = data_get(self.data, params[0], None)
        return self._v_required(attribute, value, params, rules) if other is not None and str(other) in params[1:] else True

    def _v_accepted(self, attribute, value, params, rules):
        return value in ("yes", "on", "1", 1, True, "true")

    def _v_numeric(self, attribute, value, params, rules):
        return is_numeric(value)

    def _v_integer(self, attribute, value, params, rules):
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        return isinstance(value, str) and bool(re.match(r"^[+-]?\d+$", value))

    def _v_string(self, attribute, value, params, rules):
        return isinstance(value, str)

    def _v_array(self, attribute, value, params, rules):
        return isinstance(value, (list, dict))

    def _v_boolean(self, attribute, value, params, rules):
        return value in (True, False, 0, 1, "0", "1")

    def _v_digits(self, attribute, value, params, rules):
        text = str(value) if not isinstance(value, bool) else ""
        return bool(re.fullmatch(r"[0-9]+", text)) and len(text) == int(params[0])

    def _v_digits_between(self, attribute, value, params, rules):
        text = str(value)
        return bool(re.fullmatch(r"[0-9]+", text)) and int(params[0]) <= len(text) <= int(params[1])

    def _v_email(self, attribute, value, params, rules):
        return isinstance(value, str) and bool(re.fullmatch(r"[^@\s]+@[^@\s]+", value)) and \
            not value.startswith(".") and ".." not in value.split("@")[0]

    def _v_date(self, attribute, value, params, rules):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return False
        return _parse_date(value) is not None

    def _v_date_format(self, attribute, value, params, rules):
        if not isinstance(value, str):
            return False
        try:
            parsed = datetime.strptime(value, _php_format(params[0]))
        except ValueError:
            return False
        return parsed.strftime(_php_format(params[0])) == value

    def _v_after_or_equal(self, attribute, value, params, rules):
        other = data_get(self.data, params[0], params[0])
        a, b = _parse_date(value), _parse_date(other if isinstance(other, str) else str(other))
        return a >= b if a and b else b is None  # PHP: $timestamp >= null is true

    def _v_after(self, attribute, value, params, rules):
        other = data_get(self.data, params[0], params[0])
        a, b = _parse_date(value), _parse_date(other if isinstance(other, str) else str(other))
        return a > b if a and b else b is None and a is not None

    def _v_min(self, attribute, value, params, rules):
        size, _ = _size(value, rules)
        return size >= float(params[0])

    def _v_max(self, attribute, value, params, rules):
        size, _ = _size(value, rules)
        return size <= float(params[0])

    def _v_size(self, attribute, value, params, rules):
        size, _ = _size(value, rules)
        return size == float(params[0])

    def _v_between(self, attribute, value, params, rules):
        size, _ = _size(value, rules)
        return float(params[0]) <= size <= float(params[1])

    def _v_in(self, attribute, value, params, rules):
        if isinstance(value, (list, dict)):
            return False
        text = "1" if value is True else "" if value is False else str(value)
        return text in params

    def _v_same(self, attribute, value, params, rules):
        return value == data_get(self.data, params[0], None)

    def _v_confirmed(self, attribute, value, params, rules):
        return value == data_get(self.data, f"{attribute}_confirmation", None)

    def _v_distinct(self, attribute, value, params, rules):
        parent = attribute.rsplit(".", 1)[0] if "." in attribute else None
        siblings = data_get(self.data, parent, []) if parent else []
        if isinstance(siblings, list) and siblings and isinstance(siblings[0], dict):
            key = attribute.rsplit(".", 1)[-1]
            values = [s.get(key) for s in siblings if isinstance(s, dict)]
        else:
            values = siblings if isinstance(siblings, list) else []
        return values.count(value) <= 1

    def _v_image(self, attribute, value, params, rules):
        if not _is_file(value):
            return False
        ext = value.filename.rsplit(".", 1)[-1].lower() if "." in value.filename else ""
        return value.mimetype in IMAGE_MIMES or ext in IMAGE_EXT

    def _v_mimes(self, attribute, value, params, rules):
        if not _is_file(value):
            return False
        ext = value.filename.rsplit(".", 1)[-1].lower() if "." in value.filename else ""
        return ext in [p.lower() for p in params]

    def _v_file(self, attribute, value, params, rules):
        return _is_file(value)

    def _v_exists(self, attribute, value, params, rules):
        table = params[0]
        column = params[1] if len(params) > 1 else attribute.rsplit(".", 1)[-1]
        values = value if isinstance(value, list) else [value]
        count = ldb.value(f"SELECT COUNT(*) AS c FROM `{table}` WHERE `{column}` IN ({ldb.in_marks(values)})", values, 0)
        return count >= len(set(map(str, values)))

    def _v_unique(self, attribute, value, params, rules):
        table = params[0]
        column = params[1] if len(params) > 1 and params[1] != "NULL" else attribute.rsplit(".", 1)[-1]
        sql = f"SELECT COUNT(*) AS c FROM `{table}` WHERE `{column}` = %s"
        args = [value]
        if len(params) > 2 and params[2] not in ("NULL", "null", ""):
            id_column = params[3] if len(params) > 3 else "id"
            sql += f" AND `{id_column}` <> %s"
            args.append(params[2])
        return ldb.value(sql, args, 0) == 0

    def _v_regex(self, attribute, value, params, rules):
        pattern = ":".join(params) if params else ""
        if len(pattern) >= 2 and pattern[0] == pattern[-1] == "/":
            pattern = pattern[1:-1]
        return bool(re.search(pattern, str(value)))


_MISSING = object()


def validate(data: dict, rules: dict, messages: dict | None = None) -> Validator:
    return Validator(data, rules, messages)
