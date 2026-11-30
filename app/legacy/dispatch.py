"""Runs the ported Laravel routes; anything not ported yet goes to the old Laravel backend
(legacy_api.enabled) or gets Laravel's 404."""
from __future__ import annotations

import logging
import traceback

from ..core import request
from . import jwtauth, kernel
from .php import PhpError, PhpFatal

log = logging.getLogger("khatashop.legacy")


def _load_routes() -> None:
    from . import routes  # noqa: F401 - registers every ported controller


_loaded = False


def handle(path: str):
    """Returns a response for a ported route, or None when the route is not ported."""
    global _loaded
    if not _loaded:
        _load_routes()
        _loaded = True
    path = path.strip("/")
    method = request.method

    if method == "OPTIONS" and path.startswith("api/") and request.headers.get("Origin") \
            and request.headers.get("Access-Control-Request-Method"):
        return _preflight()

    found, params = kernel.match(method, path)
    if found is None:
        return None
    if found == "405":
        allowed = ", ".join(params)
        return error_page(f"The {method} method is not supported for route {path}. Supported methods: {allowed}.",
                          "Symfony\\Component\\HttpKernel\\Exception\\MethodNotAllowedHttpException", 405,
                          http_exception=True)
    lreq = kernel.LRequest(params=params)
    from .parray import set_request
    set_request(lreq)
    if found.guard:
        if jwtauth.user(lreq, found.guard) is None:
            return unauthenticated(lreq)
    try:
        return found.handler(lreq, **params)
    except PhpFatal as exc:
        log.warning("Legacy %s %s: %s: %s", method, path, exc.php_class, exc)
        return error_page(str(exc), exc.php_class, 500)
    except PhpError as exc:
        log.warning("Legacy %s %s: %s", method, path, exc)
        return server_error(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("Legacy %s %s failed", method, path)
        return server_error(exc)


def unauthenticated(lreq):
    """auth:<guard> middleware: JSON requests get 401, others are sent to /unauthenticated."""
    if lreq.expects_json():
        return kernel.json({"message": "Unauthenticated."}, 401)
    return kernel.redirect(lreq.root + "/unauthenticated")


def unauthenticated_page():
    """routes/web.php: GET /unauthenticated"""
    return kernel.json({"errors": "Authentication Failed", "status_code": 401,
                        "message": "API token does not exist or has expired. Please log in again."}, 401)


def server_error(exc):
    """An uncaught exception."""
    name = getattr(exc, "php_class", None) or {"QueryError": "Illuminate\\Database\\QueryException",
                                                "PhpError": "ErrorException"}.get(type(exc).__name__, type(exc).__name__)
    return error_page(str(exc) or "Server Error", name, 500)


TITLES = {400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
          419: "Page Expired", 429: "Too Many Requests", 500: "Server Error", 503: "Service Unavailable"}


def error_page(message: str, exception: str, status: int, http_exception: bool = False):
    """Laravel's error answer. JSON clients (Accept: application/json): with APP_DEBUG on (as in the
    old app's .env) a pretty-printed body with the exception, otherwise {"message": ...}.
    Other clients get an HTML error page."""
    from ..core import current_app
    from . import phpjson
    debug = current_app.config["KS"]["legacy_api"].get("app_debug", True)
    if not kernel.LRequest().expects_json():
        title = TITLES.get(status, "Error")
        text = f"{exception}: {message}" if debug and status >= 500 else title
        html = ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n    <meta charset=\"utf-8\" />\n"
                f"    <title>{title}</title>\n</head>\n<body>\n    <h1>{status} | {title}</h1>\n"
                f"    <p>{_html_escape(text)}</p>\n</body>\n</html>")
        return kernel.raw(html, status, "text/html; charset=utf-8")
    if not debug:
        return kernel.json({"message": message if http_exception else "Server Error"}, status)
    body = phpjson.dumps_pretty({"message": message, "exception": exception, "file": "", "line": 0, "trace": []})
    return kernel.raw(body, status, "application/json")


def _html_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def not_found(path: str):
    return error_page(f"The route {path.strip('/')} could not be found.",
                      "Symfony\\Component\\HttpKernel\\Exception\\NotFoundHttpException", 404, http_exception=True)


def _preflight():
    from ..core import Response
    resp = Response("", status=204)
    resp.headers.set("Access-Control-Allow-Origin", "*")
    resp.headers.set("Access-Control-Allow-Methods", request.headers.get("Access-Control-Request-Method") or "*")
    if request.headers.get("Access-Control-Request-Headers"):
        resp.headers.set("Access-Control-Allow-Headers", request.headers.get("Access-Control-Request-Headers"))
    resp.headers.set("Access-Control-Max-Age", "0")
    resp.headers.set("Cache-Control", "no-cache, private")
    return resp


def describe_error(exc) -> str:
    return "".join(traceback.format_exception_only(type(exc), exc)).strip()
