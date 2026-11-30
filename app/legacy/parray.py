"""PHP arrays and the request-wide `auth()` of the old Laravel app.

PhpArray behaves like a PHP array for the things the old code relies on:
  * keys "4", 4, 4.0, True become the integer 4; "04", "4.5" and "abc" stay strings; None becomes ""
  * append() (PHP's $a[] = x) uses the next integer key
  * phpjson writes it as a JSON list when its keys are 0..n-1, otherwise as an object
"""
from __future__ import annotations

import re

from ..core import g

_INT_KEY = re.compile(r"^(0|-?[1-9][0-9]*)$")


def php_key(key):
    if isinstance(key, bool):
        return int(key)
    if isinstance(key, int):
        return key
    if isinstance(key, float):
        return int(key)
    if key is None:
        return ""
    text = str(key)
    if _INT_KEY.match(text) and -(2 ** 63) <= int(text) < 2 ** 63:
        return int(text)
    return text


class PhpArray(dict):
    def __init__(self, *args, **kwargs):
        super().__init__()
        for k, v in dict(*args, **kwargs).items():
            self[k] = v

    def __setitem__(self, key, value):
        super().__setitem__(php_key(key), value)

    def __getitem__(self, key):
        return super().__getitem__(php_key(key))

    def __contains__(self, key):
        return super().__contains__(php_key(key))

    def get(self, key, default=None):
        return super().get(php_key(key), default)

    def pop(self, key, *default):
        return super().pop(php_key(key), *default)

    def append(self, value):
        ints = [k for k in self if isinstance(k, int)]
        self[max(ints) + 1 if ints and max(ints) >= 0 else 0] = value


def from_pairs(*pairs) -> PhpArray:
    """array(k1 => v1, k2 => v2, ...); a pair given as (None, v) is a value without a key."""
    out = PhpArray()
    for pair in pairs:
        if isinstance(pair, tuple) and len(pair) == 2 and pair[0] is not _NOKEY:
            out[pair[0]] = pair[1]
        else:
            out.append(pair[1] if isinstance(pair, tuple) else pair)
    return out


_NOKEY = object()
NOKEY = _NOKEY


# ------------------------------------------------------------------------------------- auth() ---

def set_request(lreq) -> None:
    g._legacy_lreq = lreq


def current_request():
    return g.get("_legacy_lreq")


def auth_user(guard: str = "api") -> dict | None:
    """auth()->user() (default guard "api": staff logins in aspirant_registration)."""
    from . import jwtauth
    lreq = current_request()
    return jwtauth.user(lreq, guard) if lreq is not None else None


def auth_attr(name: str, guard: str = "api"):
    """auth()->user()->name: PHP's warning when nobody is signed in; a missing column reads as null."""
    from .php import PhpError
    user = auth_user(guard)
    if user is None:
        raise PhpError(f'Attempt to read property "{name}" on null')
    return user.get(name)
