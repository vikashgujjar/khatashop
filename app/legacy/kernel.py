"""The parts of Laravel the old app APIs rely on, rebuilt so the answers stay byte-for-byte the same.

* LRequest     - $request: query + body input merged, PHP-style a[]=1 / a[k]=v arrays, Laravel's
                 TrimStrings and ConvertEmptyStringsToNull middleware, files, bearer token
* json()       - response()->json(): PHP json_encode output and Laravel's headers (+ CORS for api/*)
* select()...  - DB::table / DB::select results with PDO's types: integers as int, FLOAT/DOUBLE as
                 float, everything else (DECIMAL, dates, "0000-00-00 00:00:00") as the exact string
* route()      - the route table of the old Laravel app (routes/api.php + routes/web.php)
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl

from ..core import Response
from ..core import request as core_request
from . import phpjson

log = logging.getLogger("khatashop.legacy")

DONT_TRIM = {"current_password", "password", "password_confirmation"}


# --------------------------------------------------------------------------------------- input ---

def _php_assign(target: dict, key: str, value) -> None:
    """PHP's parse_str: a[]=1, a[k]=v, a[k][]=v build nested arrays."""
    m = re.match(r"^([^\[\]]*)((?:\[[^\]]*\])*)$", key)
    if not m or not m.group(2):
        target[key] = value
        return
    parts = [m.group(1)] + re.findall(r"\[([^\]]*)\]", m.group(2))
    node = target
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if part == "":
            part = _next_index(node)
        elif isinstance(node, dict) and part.isdigit() and not (len(part) > 1 and part.startswith("0")):
            part = int(part)
        if last:
            node[part] = value
        else:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child


def _next_index(node: dict) -> int:
    ints = [k for k in node if isinstance(k, int)]
    return max(ints) + 1 if ints else 0


def _listify(value):
    """{0: a, 1: b} -> [a, b] (a PHP list), recursively."""
    if isinstance(value, dict):
        value = {k: _listify(v) for k, v in value.items()}
        if value and all(isinstance(k, int) for k in value) and list(value) == list(range(len(value))):
            return list(value.values())
        return value
    if isinstance(value, list):
        return [_listify(v) for v in value]
    return value


def parse_pairs(pairs) -> dict:
    out: dict = {}
    for k, v in pairs:
        _php_assign(out, k, v)
    return _listify(out)


def _clean(value, key: str | None = None):
    """Laravel's TrimStrings + ConvertEmptyStringsToNull (they also run on JSON bodies)."""
    if isinstance(value, dict):
        return {k: _clean(v, k if isinstance(k, str) else key) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v, key) for v in value]
    if isinstance(value, str):
        if key not in DONT_TRIM:
            value = value.strip(" \t\n\r\0\x0B")
        return None if value == "" else value
    return value


class LRequest:
    """What the Laravel controllers call $request."""

    def __init__(self, req=None, params: dict | None = None):
        req = req or core_request
        self.raw = req
        self.method = req.method
        self.path = req.path.lstrip("/")
        self.params = params or {}
        self.headers = req.headers
        self.query = _clean(parse_pairs(parse_qsl(req.query_string.decode("latin-1") if isinstance(
            req.query_string, bytes) else (req.query_string or ""), keep_blank_values=True)))
        body: dict = {}
        ctype = (req.headers.get("Content-Type") or "").lower()
        if "json" in ctype:
            data = req.get_json(silent=True)
            body = data if isinstance(data, dict) else ({} if data is None else {"0": data})
        elif req.method not in ("GET", "HEAD"):
            body = parse_pairs(req.form.items(multi=True)) if hasattr(req.form, "items") else {}
        self.body = _clean(body)
        files: dict = {}
        if req.files:
            for k, f in req.files.items(multi=True):
                if getattr(f, "filename", ""):
                    _php_assign(files, k, f)
        self.files = _listify(files)
        # Laravel's input(): the body first, then query keys the body does not have
        self._all = {**self.body, **{k: v for k, v in self.query.items() if k not in self.body}}

    # --- input --------------------------------------------------------------------------------
    def all(self) -> dict:
        merged = dict(self._all)
        merged.update(self.files)
        return merged

    def input(self, key: str | None = None, default=None):
        if key is None:
            return dict(self._all)
        return data_get(self._all, key, default)

    def get(self, key, default=None):
        return self.input(key, default)

    def __getattr__(self, name):
        # $request->name: input first, then files, then route parameters (Laravel's __get)
        if name.startswith("_") or name in ("raw",):
            raise AttributeError(name)
        if name in self._all:
            return self._all[name]
        if name in self.files:
            return self.files[name]
        return self.params.get(name)

    def has(self, key: str) -> bool:
        return data_get(self.all(), key, _MISSING) is not _MISSING

    def filled(self, key: str) -> bool:
        value = data_get(self.all(), key, None)
        return not blank(value)

    def file(self, key: str):
        return data_get(self.files, key, None)

    def hasFile(self, key: str) -> bool:  # noqa: N802 - Laravel name
        f = self.file(key)
        return bool(f is not None and not isinstance(f, (list, dict)) and getattr(f, "filename", ""))

    def header(self, key: str, default=None):
        return self.headers.get(key, default)

    def bearer_token(self) -> str | None:
        header = self.headers.get("Authorization") or ""
        m = re.search(r"Bearer\s*(\S+)", header, re.I)
        return m.group(1) if m else None

    @property
    def url(self) -> str:
        """$request->url(): scheme://host/path without the query string."""
        return f"{self.raw.scheme}://{self.raw.host}/{self.path}"

    @property
    def root(self) -> str:
        return f"{self.raw.scheme}://{self.raw.host}"

    def expects_json(self) -> bool:
        accept = (self.headers.get("Accept") or "").lower()
        ajax = (self.headers.get("X-Requested-With") or "") == "XMLHttpRequest"
        pjax = bool(self.headers.get("X-PJAX"))
        return (ajax and not pjax and "*/*" in accept) or "/json" in accept or "+json" in accept

    def ip(self) -> str | None:
        return self.raw.remote_addr


_MISSING = object()


def data_get(data, key: str, default=None):
    if key in data if isinstance(data, dict) else False:
        return data[key]
    node = data
    for part in key.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return default
    return node


def blank(value) -> bool:
    """Laravel's blank(): null, "" (after trim), empty array."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


# ------------------------------------------------------------------------------------ responses ---

def _cors(resp: Response, lreq_path: str) -> Response:
    """config/cors.php: paths api/*, every origin, method and header allowed."""
    if lreq_path.startswith("api/") and core_request.headers.get("Origin"):
        resp.headers.set("Access-Control-Allow-Origin", "*")
    return resp


def json(data, status: int = 200, headers: dict | None = None) -> Response:
    """response()->json($data, $status); null data is sent as {} (Symfony's JsonResponse)."""
    body = "{}" if data is None else phpjson.dumps(data)
    resp = Response(body, status=status, mimetype="application/json")
    resp.headers.set("Content-Type", "application/json")
    resp.headers.set("Cache-Control", "no-cache, private")
    for k, v in (headers or {}).items():
        resp.headers.set(k, v)
    return _cors(resp, core_request.path.lstrip("/"))


def raw(body: str | bytes, status: int = 200, content_type: str = "text/html; charset=UTF-8") -> Response:
    resp = Response(body, status=status, content_type=content_type)
    resp.headers.set("Cache-Control", "no-cache, private")
    return _cors(resp, core_request.path.lstrip("/"))


def redirect(url: str, status: int = 302) -> Response:
    html = (f'<!DOCTYPE html>\n<html>\n    <head>\n        <meta charset="UTF-8" />\n        <meta http-equiv="refresh" '
            f'content="0;url=\'{url}\'" />\n\n        <title>Redirecting to {url}</title>\n    </head>\n    <body>\n'
            f'        Redirecting to <a href="{url}">{url}</a>.\n    </body>\n</html>')
    resp = raw(html, status)
    resp.headers.set("Location", url)
    return resp


# ------------------------------------------------------------------------------------- routing ---

@dataclass
class Route:
    methods: tuple
    uri: str                 # e.g. "api/customer/order_details" or "payment/response/{order_id}"
    handler: object
    guard: str | None = None  # "customer", "driver", "api" (staff) or None
    pattern: re.Pattern = field(init=False)

    def __post_init__(self):
        rx = re.sub(r"/\\\{(\w+)\\\?\\\}", r"(?:/(?P<\1>[^/]+))?", re.escape(self.uri))
        rx = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", rx)
        self.pattern = re.compile("^" + rx + "$")


ROUTES: list[Route] = []


def route(methods, uri: str, guard: str | None = None):
    """Registers a ported Laravel route. GET routes also answer HEAD, as in Laravel."""
    methods = tuple(m.upper() for m in ([methods] if isinstance(methods, str) else methods))
    if "GET" in methods and "HEAD" not in methods:
        methods += ("HEAD",)

    def deco(fn):
        ROUTES.append(Route(methods, uri.strip("/"), fn, guard))
        return fn
    return deco


def match(method: str, path: str):
    """Returns (route, params) for a ported route, ("405", allowed) or (None, None)."""
    path = path.strip("/")
    allowed = []
    for r in ROUTES:
        m = r.pattern.match(path)
        if not m:
            continue
        if method in r.methods:
            return r, {k: v for k, v in m.groupdict().items() if v is not None}
        allowed.extend(x for x in r.methods if x not in allowed)
    if allowed:
        return "405", allowed
    return None, None


def to_response(value, status: int = 200):
    """Router::toResponse(): what a controller returns becomes the response. Arrays and objects are
    sent as JSON; strings, numbers, booleans and null as a text/html body ("1" for true, "" for null)."""
    from ..core import Response as _Resp
    if isinstance(value, _Resp):
        return value
    if isinstance(value, (dict, list)):
        return json(value, status)
    if value is None or value is False:
        text = ""
    elif value is True:
        text = "1"
    else:
        from .php import to_str
        text = to_str(value)
    return raw(text, status)


def php_exit(output: str):
    """echo ...; exit; — PHP's own output with PHP's default header, nothing from Laravel."""
    from ..core import Response as _Resp
    return _Resp(output, status=200, content_type="text/html; charset=UTF-8")
