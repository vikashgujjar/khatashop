"""Per-user page access ("assign control"): an outlet admin or super admin can choose exactly which
pages, and which reports, one staff login may open.

A login without a row here keeps its role's defaults (app/roles.py ACCESS), so nothing changes until
an admin customises someone. With a row, only the keys listed in it are allowed:
  page keys   the access keys of app/roles.py ("tables", "billing", "bills", "menu", ...)
  report keys "report:<kind>" for each report of app/models/report.py ("report:gst_monthly", ...)
The restaurant's modules (turned on by the super admin) still apply on top of this.
"""
from __future__ import annotations
import json
import threading

from .. import db
from ..core import g
from ..errors import ValidationError
from ..utils import now

# Shown on the staff form, in this order: (key, label, hint)
PAGES = [
    ("dashboard", "Dashboard", "Sales summary on the home page"),
    ("tables", "Table View", "Table orders, KOTs, printing bills"),
    ("kitchen", "Kitchen (KOT)", "Kitchen screen"),
    ("billing", "Generate Bill", "New quick bills, pickup and delivery"),
    ("bills", "Bill Detail", "List of saved bills, Excel export"),
    ("online", "Online orders", "Order Detail, Item Summary"),
    ("online_admin", "Online settings", "Drivers, Discount, Delivery Charges"),
    ("customers", "Customers", "Feedback Users, Users"),
    ("inventory", "Inventory", "Procurement, formula, ingredients, vendors"),
    ("issuing", "Issuing & Consumption", "Issuing and consumption notes"),
    ("menu", "Menu", "Menu categories, items, menu PDF"),
    ("staff", "Staff Logins", "Add / edit logins and their access"),
    ("attendance", "Attendance", "Attendance sheet"),
    ("admin_tables", "Manage Tables", "Add, rename and turn off tables"),
]
PAGE_KEYS = [k for k, _l, _h in PAGES]
REPORT_PREFIX = "report:"

_ready = False
_lock = threading.Lock()


def ensure_schema() -> None:
    global _ready
    if _ready:
        return
    with _lock:
        if not _ready:
            db.create_table(
                "CREATE TABLE IF NOT EXISTS ks_user_access ("
                " user_id INT NOT NULL PRIMARY KEY,"
                " company_detail_id INT NOT NULL,"
                " access TEXT NOT NULL,"
                " updated DATETIME NOT NULL,"
                " updated_by INT NOT NULL DEFAULT 0"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
            )
            _ready = True


def report_kinds() -> dict:
    from .report import REPORTS
    return REPORTS


def custom(user_id: int) -> set | None:
    """The keys chosen for this login, or None when it uses its role's defaults."""
    ensure_schema()
    raw = db.fetch_value("SELECT access FROM ks_user_access WHERE user_id = %s", (user_id,))
    if raw is None:
        return None
    try:
        return set(json.loads(raw))
    except ValueError:
        return set()


def for_user(user: dict) -> set | None:
    """custom() of the signed-in staff login, read once per request (so a change applies at once)."""
    if not user or user.get("role") == "super" or not user.get("id"):
        return None
    cache = g.get("_user_access")
    if cache is None:
        cache = {}
        g._user_access = cache
    if user["id"] not in cache:
        cache[user["id"]] = custom(user["id"])
    return cache[user["id"]]


def role_defaults(user_type: int) -> set:
    """What a role may open without customising: page keys and report keys."""
    from ..roles import ACCESS, FULL
    keys = {k for k in PAGE_KEYS if user_type in FULL or user_type in ACCESS.get(k, set())}
    if "reports" in ACCESS and (user_type in FULL or user_type in ACCESS["reports"]):
        for kind in report_kinds():
            if kind == "online_orders" and "online" not in keys:
                continue
            if kind in ("ingredient_stock", "item_consumption") and "inventory" not in keys:
                continue
            keys.add(REPORT_PREFIX + kind)
    return keys


def defaults_by_role() -> dict:
    from .staff import ROLES
    return {code: sorted(role_defaults(code)) for code in ROLES}


def from_form(form) -> set | None:
    """The access chosen on the staff form: None = role defaults."""
    if form.get("access_mode") != "custom":
        return None
    allowed_keys = set(PAGE_KEYS) | {REPORT_PREFIX + k for k in report_kinds()}
    chosen = set(form.getlist("access")) if hasattr(form, "getlist") else set(form.get("access") or [])
    unknown = chosen - allowed_keys
    if unknown:
        raise ValidationError("One of the selected pages is not known. Please reload the page.")
    return chosen


def save(company_id: int, user_id: int, keys: set | None, editor_id: int = 0) -> None:
    ensure_schema()
    if keys is None:
        db.execute("DELETE FROM ks_user_access WHERE user_id = %s", (user_id,))
        return
    db.execute(
        "INSERT INTO ks_user_access (user_id, company_detail_id, access, updated, updated_by) VALUES (%s, %s, %s, %s, %s) "
        "ON DUPLICATE KEY UPDATE company_detail_id = VALUES(company_detail_id), access = VALUES(access), "
        "updated = VALUES(updated), updated_by = VALUES(updated_by)",
        (user_id, company_id, json.dumps(sorted(keys)), now(), editor_id),
    )


def customised_ids(company_id: int) -> set:
    ensure_schema()
    return {r["user_id"] for r in db.fetch_all("SELECT user_id FROM ks_user_access WHERE company_detail_id = %s", (company_id,))}


def form_context(person: dict | None, form: dict, editing_self: bool) -> dict:
    """What the access section of the staff form needs."""
    from .staff import ROLES
    chosen = custom(person["id"]) if person else None
    if form.get("access_mode") is not None:             # the form was posted back with an error
        mode = form.get("access_mode")
        chosen = set(form.get("access_list") or []) if mode == "custom" else None
    else:
        mode = "custom" if chosen is not None else "role"
    user_type = int(form.get("user_type", 8)) if str(form.get("user_type", "")).lstrip("-").isdigit() else 8
    current = chosen if chosen is not None else role_defaults(user_type)
    return {
        "access_pages": PAGES,
        "access_reports": list(report_kinds().items()),
        "access_mode": mode,
        "access_current": sorted(current),
        "access_defaults": defaults_by_role(),
        "access_locked": editing_self,
        "role_names": ROLES,
    }
