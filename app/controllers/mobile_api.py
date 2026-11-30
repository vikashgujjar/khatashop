"""Old app-facing API URLs (customer app, driver app, website, attendance machine, payments).

Every old URL is answered at the same path by the Python port of the Laravel app (app/legacy).
The old Laravel backend is only used when legacy_api.enabled is true, for a URL that is not ported, or
while legacy_api.jwt_secret is not set (without it the old login tokens could not be checked here).
"""
from __future__ import annotations
import http.client
import logging
from urllib.parse import urlsplit

from ..core import Blueprint, Response, current_app, jsonify, request

log = logging.getLogger("khatashop.mobile_api")
bp = Blueprint("mobile_api", __name__)
legacy = Blueprint("legacy_api", __name__)

HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
               "transfer-encoding", "upgrade", "content-encoding", "content-length", "host"}


# ------------------------------------------------------------- forwarding --

def _forward(path: str):
    cfg = current_app.config["KS"]["legacy_api"]
    if not cfg.get("enabled", True):
        return jsonify({"success": False, "status_code": 503, "message": "This endpoint has not been moved to the new server yet."}), 503
    base = urlsplit(cfg["base_url"].rstrip("/"))
    target = (base.path or "") + "/" + path.lstrip("/")
    query = request.query_string.decode("latin-1")
    if query:
        target += "?" + query
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
    headers["X-Forwarded-For"] = request.headers.get("X-Forwarded-For", request.remote_addr or "")
    headers["X-Forwarded-Host"] = request.host
    body = request.get_data()
    conn_class = http.client.HTTPSConnection if base.scheme == "https" else http.client.HTTPConnection
    conn = conn_class(base.hostname, base.port, timeout=cfg.get("timeout_seconds", 30))
    try:
        conn.request(request.method, target, body=body if body or request.method not in ("GET", "HEAD") else None,
                     headers=headers)
        upstream = conn.getresponse()
        content = upstream.read()
        status = upstream.status
        out_headers = [(k, v) for k, v in upstream.getheaders() if k.lower() not in HOP_HEADERS]
    except (OSError, http.client.HTTPException) as exc:
        log.error("Legacy API %s %s failed: %s", request.method, path, exc)
        return jsonify({"success": False, "status_code": 502, "message": "The service is temporarily unavailable. Please try again."}), 502
    finally:
        conn.close()
    log.debug("Forwarded %s /%s -> %s", request.method, path, status)
    return Response(content, status=status, headers=out_headers)


METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def _serve(path: str):
    """Laravel routes rebuilt in Python (app/legacy) answer here; the rest still go to Laravel
    while legacy_api.enabled is true, otherwise they get Laravel's 404."""
    from ..legacy import dispatch
    cfg = current_app.config["KS"]["legacy_api"]
    if cfg.get("jwt_secret") or not cfg.get("enabled", True):
        resp = dispatch.handle(path)
        if resp is not None:
            return resp
    if cfg.get("enabled", True):
        return _forward(path)
    return dispatch.not_found(path)


@legacy.route("/api/<path:subpath>", methods=METHODS)
def forward_api(subpath):
    return _serve("api/" + subpath)


@legacy.route("/payment/<path:subpath>", methods=METHODS)
def forward_payment(subpath):
    return _serve("payment/" + subpath)


@legacy.route("/unauthenticated", methods=METHODS)
def forward_unauthenticated():
    return _serve("unauthenticated")
