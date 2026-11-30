"""routes/web.php of the old Laravel app (the parts that are not payment pages)."""
from __future__ import annotations

from . import dispatch
from .kernel import route


@route("GET", "unauthenticated")
def unauthenticated(lreq):
    return dispatch.unauthenticated_page()
