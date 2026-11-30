"""The JWT login tokens of the old Laravel app (tymon/jwt-auth 2.x, HS256), made and checked the same way,
so tokens issued by Laravel keep working here and tokens made here work in the apps unchanged.

Token:  header {"typ":"JWT","alg":"HS256"}
        payload {"iss": <request url>, "iat", "exp", "nbf", "jti": 16 random letters/digits,
                 "sub": "<user id>", "prv": sha1(<Laravel model class>)}   (prv locks the token to its guard)
        signed with legacy_api.jwt_secret (Laravel's JWT_SECRET, used as plain text)
Tokens are found where tymon looks: Authorization: Bearer, ?token=, token in the body, cookie "token".
Logout puts the token's jti on a blacklist (table ks_jwt_blacklist).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json as _json
import secrets
import string
import threading
import time

from .. import db
from ..core import current_app
from . import ldb

GUARDS = {
    "customer": {"model": "App\\Models\\Customer", "table": "customers", "key": "customer_id"},
    "driver": {"model": "App\\Models\\Driver", "table": "drivers", "key": "id"},
    "api": {"model": "App\\Models\\Aspirant_registration", "table": "aspirant_registration",
            "key": "aspirant_registration_id"},
}
ALPHANUM = string.ascii_letters + string.digits
_table_ready = False
_table_lock = threading.Lock()


def _cfg() -> dict:
    return current_app.config["KS"]["legacy_api"]


def secret() -> bytes:
    value = _cfg().get("jwt_secret") or ""
    if not value:
        raise RuntimeError("legacy_api.jwt_secret is not set in db_config.json (copy JWT_SECRET from Laravel's .env)")
    return value.encode("utf-8")


def ttl_minutes() -> int:
    """auth()->factory()->getTTL()"""
    return int(_cfg().get("jwt_ttl") or 52560000)


def prv(guard: str) -> str:
    return hashlib.sha1(GUARDS[guard]["model"].encode()).hexdigest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _dumps(obj) -> str:
    # lcobucci/jwt: JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE
    return _json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def issue(guard: str, user_id, issuer: str, issued_at: int | None = None) -> str:
    """auth()->guard($guard)->login($user): a new token (a refreshed one keeps its first iat)."""
    now = int(time.time())
    header = _b64(_dumps({"typ": "JWT", "alg": "HS256"}).encode())
    payload = _b64(_dumps({
        "iss": issuer, "iat": now if issued_at is None else issued_at, "exp": now + ttl_minutes() * 60, "nbf": now,
        "jti": "".join(secrets.choice(ALPHANUM) for _ in range(16)),
        "sub": str(user_id), "prv": prv(guard),
    }).encode())
    sig = _b64(hmac.new(secret(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def decode(token: str, check_blacklist: bool = True) -> dict | None:
    """The payload of a valid, unexpired, not-blacklisted token; otherwise None."""
    try:
        h, p, s = token.split(".")
        header = _json.loads(_unb64(h))
        if header.get("alg") != "HS256":
            return None
        expected = _b64(hmac.new(secret(), f"{h}.{p}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, s):
            return None
        payload = _json.loads(_unb64(p))
    except (ValueError, TypeError, AttributeError, UnicodeDecodeError):
        return None
    now = int(time.time())
    for claim in ("iss", "iat", "exp", "nbf", "sub", "jti"):
        if claim not in payload:
            return None
    try:
        if int(payload["exp"]) <= now or int(payload["nbf"]) > now or int(payload["iat"]) > now:
            return None
    except (TypeError, ValueError):
        return None
    if check_blacklist and is_blacklisted(str(payload["jti"])):
        return None
    return payload


def token_from(lreq) -> str | None:
    """tymon's parser chain: Authorization header, query string, input, cookie."""
    token = lreq.bearer_token()
    if token:
        return token
    for source in (lreq.query, lreq.body):
        value = source.get("token") if isinstance(source, dict) else None
        if isinstance(value, str) and value:
            return value
    return lreq.raw.cookies.get("token") or None


def user(lreq, guard: str) -> dict | None:
    """auth()->guard($guard)->user(): the logged-in row (PDO types) or None."""
    cache = getattr(lreq, "_users", None)
    if cache is None:
        cache = {}
        object.__setattr__(lreq, "_users", cache)
    if guard in cache:
        return cache[guard]
    found = None
    token = token_from(lreq)
    payload = decode(token) if token else None
    if payload and ("prv" not in payload or payload["prv"] == prv(guard)):
        g = GUARDS[guard]
        found = ldb.first(f"SELECT * FROM `{g['table']}` WHERE `{g['key']}` = %s LIMIT 1", (payload["sub"],))
    cache[guard] = found
    if found is not None:
        object.__setattr__(lreq, "_token", token)
        object.__setattr__(lreq, "_payload", payload)
    return found


def set_user(lreq, guard: str, row: dict, token: str) -> None:
    """After login(): later user() calls in the same request return this row."""
    cache = getattr(lreq, "_users", None)
    if cache is None:
        cache = {}
        object.__setattr__(lreq, "_users", cache)
    cache[guard] = row
    object.__setattr__(lreq, "_token", token)


# ------------------------------------------------------------------------------------ blacklist ---

def _ensure_table() -> None:
    global _table_ready
    if _table_ready:
        return
    with _table_lock:
        if not _table_ready:
            db.create_table(
                "CREATE TABLE IF NOT EXISTS ks_jwt_blacklist ("
                " jti VARCHAR(64) NOT NULL PRIMARY KEY,"
                " valid_until INT NOT NULL,"
                " created DATETIME NOT NULL"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
            )
            _table_ready = True


def is_blacklisted(jti: str) -> bool:
    _ensure_table()
    return bool(ldb.value("SELECT COUNT(*) AS c FROM ks_jwt_blacklist WHERE jti = %s", (jti,), 0))


def refresh(token: str, issuer: str, guard: str = "api") -> str:
    """auth()->refresh(): the old token goes on the blacklist, the new one keeps sub and iat."""
    payload = decode(token)
    if payload is None:
        from .php import PhpException
        raise PhpException("The token has been blacklisted", "Tymon\\JWTAuth\\Exceptions\\TokenBlacklistedException")
    invalidate(token)
    return issue(guard, payload["sub"], issuer, int(payload["iat"]))


def invalidate(token: str) -> bool:
    """auth()->logout() / JWTAuth::invalidate(): the token stops working. False when the token is
    not valid (tymon then throws, and the controllers answer "Failed to log out.")."""
    payload = decode(token, check_blacklist=False) if token else None
    if payload is None:
        return False
    _ensure_table()
    ldb.statement("INSERT IGNORE INTO ks_jwt_blacklist (jti, valid_until, created) VALUES (%s, %s, NOW())",
                  (str(payload.get("jti")), int(payload.get("exp") or 0)))
    return True
