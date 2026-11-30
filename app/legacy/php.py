"""PHP / Laravel behaviour the old controllers depend on.

* PhpError        - Laravel turns PHP warnings into exceptions; the controllers' catch blocks then
                    return their message (e.g. 'Undefined array key "rate"'), so the text must match
* arr()/prop()    - $a['k'] / $o->k with PHP's warnings
* to_str()        - PHP's (string) conversion (floats with precision 14: 0.1 + 0.2 -> "0.3")
* php_round()     - round() rounds halves away from zero (Python's round() does not)
* str_limit()     - Str::limit()
* php_date()      - date($format)
* aes_cbc_decrypt - openssl_decrypt(..., 'AES-256-CBC', OPENSSL_RAW_DATA) in pure Python
* http_get()      - Http::get(): Guzzle-style URL encoding, timeout, retries
"""
from __future__ import annotations

import json as _json
import math
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .phpjson import PhpObject


class PhpError(Exception):
    """A PHP warning that Laravel turns into an ErrorException (caught by the controllers' catch blocks)."""


class PhpException(PhpError):
    """Any other PHP \\Exception (caught by `catch (\\Exception $e)`), with its class name."""

    def __init__(self, message: str, php_class: str = "Exception"):
        super().__init__(message)
        self.php_class = php_class


class PhpFatal(BaseException):
    """A PHP \\Error (TypeError, Error ...): NOT caught by `catch (\\Exception $e)` in the controllers,
    so it reaches Laravel's error page. Subclassing BaseException keeps `except Exception` from catching it."""

    def __init__(self, message: str, php_class: str = "Error"):
        super().__init__(message)
        self.php_class = php_class


def array_push_target(value):
    """array_push($value, ...) needs an array."""
    if isinstance(value, list):
        return value
    raise PhpFatal(f"array_push(): Argument #1 ($array) must be of type array, {type_name(value)} given", "TypeError")


_MISSING = object()


def type_name(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (list, dict)) and not isinstance(value, PhpObject):
        return "array"
    return "stdClass"


def arr(value, key):
    """$value[$key] with PHP 8's warnings."""
    if isinstance(value, (dict, list)) and not isinstance(value, PhpObject):
        if isinstance(value, list):
            if isinstance(key, int) and 0 <= key < len(value):
                return value[key]
        elif key in value:
            return value[key]
        k = f'"{key}"' if isinstance(key, str) and not str(key).isdigit() else key
        raise PhpError(f"Undefined array key {k}")
    if value is None or isinstance(value, (bool, int, float)):
        raise PhpError(f"Trying to access array offset on {type_name(value)}")  # PHP 8.5 wording
    if isinstance(value, str):
        if isinstance(key, int) and 0 <= key < len(value):
            return value[key]
        if not isinstance(key, int):
            raise PhpFatal(f"Cannot access offset of type {type_name(key)} on string", "TypeError")
        raise PhpError(f"Uninitialized string offset {key}")
    raise PhpError("Cannot use object of type stdClass as array")


def coalesce(value, *keys, default=None):
    """$value['a']['b'] ?? $default (no warnings)."""
    node = value
    for k in keys:
        if isinstance(node, dict) and k in node and node[k] is not None:
            node = node[k]
        elif isinstance(node, list) and isinstance(k, int) and 0 <= k < len(node) and node[k] is not None:
            node = node[k]
        else:
            return default
    return node


def prop(obj, name):
    """$obj->name with PHP 8's warnings."""
    if obj is None:
        raise PhpError(f'Attempt to read property "{name}" on null')
    if isinstance(obj, dict):
        if name in obj:
            return obj[name]
        raise PhpError(f"Undefined property: stdClass::${name}")
    raise PhpError(f'Attempt to read property "{name}" on {type_name(obj)}')


def json_decode(text, assoc: bool = False):
    """json_decode(): objects become PhpObject (or dict with assoc), invalid JSON -> None."""
    if text is None:
        return None
    if not isinstance(text, str):
        raise PhpError(f"json_decode(): Argument #1 ($json) must be of type string, {type_name(text)} given")
    try:
        return _json.loads(text, object_pairs_hook=(lambda pairs: dict(pairs)) if assoc
                           else (lambda pairs: PhpObject(pairs)))
    except ValueError:
        return None


def empty(value) -> bool:
    """PHP's empty()."""
    return value is None or value is False or value == 0 and not isinstance(value, str) or value in ("", "0") \
        or (isinstance(value, (list, dict)) and len(value) == 0)


def to_number(value):
    """PHP's numeric conversion of a value used in arithmetic."""
    if value is None or value is False:
        return 0
    if value is True:
        return 1
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            return int(text)
        except ValueError:
            pass
        try:
            return float(text)
        except ValueError:
            pass
        m = re.match(r"^\s*[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", value)
        if m:
            raise PhpError(f'A non-numeric value encountered')
        raise PhpError(f"Unsupported operand types: string")
    raise PhpError(f"Unsupported operand types: {type_name(value)}")


def to_float(value) -> float:
    return float(to_number(value))


def php_float_str(value: float) -> str:
    """(string)$float: precision 14, like PHP."""
    if math.isnan(value):
        return "NAN"
    if math.isinf(value):
        return "INF" if value > 0 else "-INF"
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    text = f"{value:.14G}"
    if "E" in text:
        mantissa, exp = text.split("E")
        if "." in mantissa:
            mantissa = mantissa.rstrip("0").rstrip(".")
        exp_num = int(exp)
        return f"{mantissa}.0E{'+' if exp_num >= 0 else '-'}{abs(exp_num)}" if "." not in mantissa \
            else f"{mantissa}E{'+' if exp_num >= 0 else '-'}{abs(exp_num)}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def to_str(value) -> str:
    """PHP string interpolation / (string) cast."""
    if value is None or value is False:
        return ""
    if value is True:
        return "1"
    if isinstance(value, float):
        return php_float_str(value)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def php_round(value, precision: int = 0) -> float:
    """PHP round(): halves away from zero, on the decimal value PHP sees (pre-rounding)."""
    number = to_float(value)
    if math.isnan(number) or math.isinf(number):
        return number
    try:
        d = Decimal(repr(number))
    except InvalidOperation:
        return number
    q = Decimal(1).scaleb(-precision)
    return float(d.quantize(q, rounding=ROUND_HALF_UP))


def str_limit(value, limit: int = 100, end: str = "...") -> str:
    """Str::limit($value, $limit, $end)."""
    text = to_str(value)
    if _strwidth(text) <= limit:
        return text
    out, width = [], 0
    for ch in text:
        w = _charwidth(ch)
        if width + w > limit:
            break
        out.append(ch)
        width += w
    return "".join(out).rstrip(" \t\n\r\0\x0B") + end


def _charwidth(ch: str) -> int:
    cp = ord(ch)
    if (0x1100 <= cp <= 0x115F or 0x2E80 <= cp <= 0xA4CF or 0xAC00 <= cp <= 0xD7A3 or 0xF900 <= cp <= 0xFAFF
            or 0xFE30 <= cp <= 0xFE4F or 0xFF00 <= cp <= 0xFF60 or 0xFFE0 <= cp <= 0xFFE6 or 0x20000 <= cp <= 0x3FFFD):
        return 2
    return 1


def _strwidth(text: str) -> int:
    return sum(_charwidth(c) for c in text)


PHP_DATE_CODES = {
    "d": lambda t: f"{t.day:02d}", "j": lambda t: str(t.day), "D": lambda t: t.strftime("%a"),
    "l": lambda t: t.strftime("%A"), "N": lambda t: str(t.isoweekday()), "w": lambda t: str(t.isoweekday() % 7),
    "m": lambda t: f"{t.month:02d}", "n": lambda t: str(t.month), "M": lambda t: t.strftime("%b"),
    "F": lambda t: t.strftime("%B"), "Y": lambda t: str(t.year), "y": lambda t: f"{t.year % 100:02d}",
    "a": lambda t: "am" if t.hour < 12 else "pm", "A": lambda t: "AM" if t.hour < 12 else "PM",
    "g": lambda t: str(t.hour % 12 or 12), "G": lambda t: str(t.hour), "h": lambda t: f"{t.hour % 12 or 12:02d}",
    "H": lambda t: f"{t.hour:02d}", "i": lambda t: f"{t.minute:02d}", "s": lambda t: f"{t.second:02d}",
    "U": lambda t: str(int(time.mktime(t.timetuple()))),
}


def php_date(fmt: str, moment: datetime) -> str:
    out, escape = [], False
    for ch in fmt:
        if escape:
            out.append(ch)
            escape = False
        elif ch == "\\":
            escape = True
        elif ch in PHP_DATE_CODES:
            out.append(PHP_DATE_CODES[ch](moment))
        else:
            out.append(ch)
    return "".join(out)


# ------------------------------------------------------------------------------------- HTTP ---

_SAFE = "!$&'()*+,;=:@/?%#[]~-._"


def guzzle_url(url: str) -> str:
    """Guzzle percent-encodes characters that are not allowed in a URI (spaces, quotes, non-ASCII)."""
    return urllib.parse.quote(url, safe=_SAFE)


class HttpResult:
    def __init__(self, status: int, body: bytes, headers=None):
        self.status = status
        self.body = body
        self.headers = headers or {}

    def successful(self) -> bool:
        return 200 <= self.status < 300

    def failed(self) -> bool:
        return self.status >= 400

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return _json.loads(self.body.decode("utf-8"))
        except ValueError:
            return None


def http_request(method: str, url: str, params: dict | None = None, headers: dict | None = None,
                 data: bytes | None = None, timeout: float = 30, retries: int = 1, retry_sleep_ms: int = 0) -> HttpResult:
    """Http::get() / Http::post(). Connection errors raise PhpError like Laravel's ConnectionException."""
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    url = guzzle_url(url)
    last_exc = None
    for attempt in range(max(1, retries)):
        req = urllib.request.Request(url, data=data, method=method.upper(),
                                     headers={"User-Agent": "GuzzleHttp/7", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as resp:
                result = HttpResult(resp.status, resp.read(), dict(resp.headers))
        except urllib.error.HTTPError as exc:
            result = HttpResult(exc.code, exc.read(), dict(exc.headers or {}))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            last_exc = exc
            if attempt + 1 < max(1, retries):
                time.sleep(retry_sleep_ms / 1000)
                continue
            raise PhpError(f"cURL error: {getattr(exc, 'reason', exc)} (see https://curl.haxx.se/libcurl/c/libcurl-errors.html) "
                           f"for {url}") from exc
        if result.successful() or attempt + 1 >= max(1, retries):
            return result
        time.sleep(retry_sleep_ms / 1000)
    raise PhpError(str(last_exc))


def http_get(url: str, params: dict | None = None, **kw) -> HttpResult:
    return http_request("GET", url, params=params, **kw)


# --------------------------------------------------------------------------------- AES (CBC) ---

_SBOX = [
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
]
_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i
_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1


def _mul(a: int, b: int) -> int:
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _expand_key(key: bytes) -> list:
    nk = len(key) // 4
    rounds = nk + 6
    words = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    for i in range(nk, 4 * (rounds + 1)):
        temp = list(words[i - 1])
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= _RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            temp = [_SBOX[b] for b in temp]
        words.append([words[i - nk][j] ^ temp[j] for j in range(4)])
    return [sum(words[4 * r:4 * r + 4], []) for r in range(rounds + 1)]


def _decrypt_block(block: bytes, round_keys: list) -> bytes:
    rounds = len(round_keys) - 1
    s = [b ^ k for b, k in zip(block, round_keys[rounds])]
    for r in range(rounds - 1, -1, -1):
        # inverse shift rows (state is column-major: s[c*4 + row])
        s = [s[((c - row) % 4) * 4 + row] for c in range(4) for row in range(4)]
        s = [_INV_SBOX[b] for b in s]
        s = [b ^ k for b, k in zip(s, round_keys[r])]
        if r:
            out = []
            for c in range(4):
                a = s[4 * c:4 * c + 4]
                out += [
                    _mul(a[0], 14) ^ _mul(a[1], 11) ^ _mul(a[2], 13) ^ _mul(a[3], 9),
                    _mul(a[0], 9) ^ _mul(a[1], 14) ^ _mul(a[2], 11) ^ _mul(a[3], 13),
                    _mul(a[0], 13) ^ _mul(a[1], 9) ^ _mul(a[2], 14) ^ _mul(a[3], 11),
                    _mul(a[0], 11) ^ _mul(a[1], 13) ^ _mul(a[2], 9) ^ _mul(a[3], 14),
                ]
            s = out
    return bytes(s)


def aes_cbc_decrypt(data: bytes, key: bytes, iv: bytes) -> bytes | None:
    """openssl_decrypt($data, 'AES-256-CBC', $key, OPENSSL_RAW_DATA, $iv): None when it fails."""
    if not data or len(data) % 16:
        return None
    key = (key + b"\0" * 32)[:32]  # OpenSSL pads/truncates the key to the cipher's key length
    iv = (iv + b"\0" * 16)[:16]
    round_keys = _expand_key(key)
    out, prev = bytearray(), iv
    for i in range(0, len(data), 16):
        block = data[i:i + 16]
        plain = _decrypt_block(block, round_keys)
        out += bytes(a ^ b for a, b in zip(plain, prev))
        prev = block
    pad = out[-1]
    if pad < 1 or pad > 16 or out[-pad:] != bytes([pad]) * pad:
        return None
    return bytes(out[:-pad])


# ------------------------------------------------------------------ comparisons and strings ---

_NUMERIC = re.compile(r"^[ \t\n\r\v\f]*[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?[ \t\n\r\v\f]*$")


def is_numeric_str(value) -> bool:
    return isinstance(value, str) and bool(_NUMERIC.match(value))


def loose_eq(a, b) -> bool:
    """PHP 8 `==`."""
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a if not isinstance(a, str) else a not in ("", "0")) == \
            bool(b if not isinstance(b, str) else b not in ("", "0"))
    if a is None and b is None:
        return True
    if a is None or b is None:
        other = b if a is None else a
        if isinstance(other, str):
            return other == ""
        if isinstance(other, (list, dict)):
            return len(other) == 0
        return not other
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        num, text = (a, b) if isinstance(a, (int, float)) else (b, a)
        if not isinstance(text, str):
            return False
        if is_numeric_str(text):
            return float(num) == float(text.strip())
        return php_float_str(float(num)) == text if isinstance(num, float) else str(num) == text
    if isinstance(a, str) and isinstance(b, str):
        if is_numeric_str(a) and is_numeric_str(b):
            return float(a.strip()) == float(b.strip())
        return a == b
    return a == b


def explode(sep: str, value) -> list:
    """explode($sep, $value): null counts as "" (only a deprecation notice in PHP 8)."""
    if isinstance(value, (list, dict)):
        raise PhpFatal(f"explode(): Argument #2 ($string) must be of type string, array given", "TypeError")
    return to_str(value).split(sep)


def isset(container, *keys) -> bool:
    """isset($a[k1][k2]...) / isset($o->p): false for missing keys and null values."""
    node = container
    for k in keys:
        if isinstance(node, list):
            if not (isinstance(k, int) and 0 <= k < len(node)):
                return False
            node = node[k]
        elif isinstance(node, dict):
            if k not in node:
                from .parray import php_key
                pk = php_key(k)
                if pk not in node:
                    return False
                k = pk
            node = node[k]
        else:
            return False
        if node is None:
            return False
    return node is not None


def arith_operand(value, op: str, other: str = "int", left: bool = True):
    """A value used in PHP 8 arithmetic: numeric strings convert, leading-numeric ones warn,
    other strings throw a TypeError ("Unsupported operand types: string - int")."""
    if isinstance(value, bool):
        return int(value)
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        if is_numeric_str(value):
            text = value.strip()
            try:
                return int(text)
            except ValueError:
                return float(text)
        if re.match(r"^\s*[+-]?(\d+(\.\d*)?|\.\d+)", value):
            raise PhpError("A non-numeric value encountered")
        pair = f"string {op} {other}" if left else f"{other} {op} string"
        raise PhpFatal(f"Unsupported operand types: {pair}", "TypeError")
    pair = f"{type_name(value)} {op} {other}" if left else f"{other} {op} {type_name(value)}"
    raise PhpFatal(f"Unsupported operand types: {pair}", "TypeError")


def deg2rad(value) -> float:
    """PHP's deg2rad(): (x / 180) * pi, which differs from math.radians() in the last digits."""
    return (to_float(value) / 180.0) * math.pi


def strtolower(value) -> str:
    return to_str(value).lower()
