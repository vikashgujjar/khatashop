"""Eloquent models of the old app, as their toArray()/JSON output looks.

Eloquent writes created_at / updated_at (and attributes cast to datetime) as UTC ISO-8601
"2023-04-06T13:51:55.000000Z" (the database holds Asia/Kolkata time), drops $hidden attributes,
and Model::update() also sets updated_at.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from ..utils import now
from . import qb

IST_OFFSET = timedelta(hours=5, minutes=30)

MODELS = {
    "Customer": {"table": "customers", "key": "customer_id", "hidden": (), "dates": ("created_at", "updated_at")},
    "Driver": {"table": "drivers", "key": "id", "hidden": (), "dates": ("created_at", "updated_at")},
    "Aspirant_registration": {"table": "aspirant_registration", "key": "aspirant_registration_id",
                              "hidden": ("password", "remember_token"),
                              "dates": ("created_at", "updated_at", "email_verified_at")},
}
GUARD_MODEL = {"customer": "Customer", "driver": "Driver", "api": "Aspirant_registration"}


def iso(value) -> str | None:
    """Carbon's toJSON(): the local (Asia/Kolkata) time written as UTC."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value)
        if text.startswith("0000-00-00"):
            return "-000001-11-30T00:00:00.000000Z"
        try:
            moment = datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            try:
                moment = datetime.strptime(text[:10], "%Y-%m-%d")
            except ValueError:
                return text
    utc = moment - IST_OFFSET
    return utc.strftime("%Y-%m-%dT%H:%M:%S.000000Z")


def to_array(model: str, row: dict | None) -> dict | None:
    if row is None:
        return None
    spec = MODELS[model]
    out = {}
    for k, v in row.items():
        if k in spec["hidden"]:
            continue
        out[k] = iso(v) if k in spec["dates"] and not isinstance(v, (list, dict)) else v
    return out


def query(model: str) -> qb.Builder:
    """Model::query() / Model::where(...)"""
    return qb.table(MODELS[model]["table"])


def update(model: str, row: dict, changes: dict) -> dict:
    """$model->update($changes): saves only real changes plus updated_at. Returns the new row."""
    spec = MODELS[model]
    dirty = {k: v for k, v in changes.items() if _differs(row.get(k), v)}
    if not dirty:
        return row
    stamp = now().strftime("%Y-%m-%d %H:%M:%S")
    values = dict(dirty)
    if "updated_at" in row:
        values.pop("updated_at", None)
        values[f"{spec['table']}.updated_at"] = stamp  # Eloquent\Builder::addUpdatedAtColumn
    qb.table(spec["table"]).where(spec["key"], row[spec["key"]]).update(values)
    new_row = dict(row)
    new_row.update(dirty)
    if "updated_at" in row:
        new_row["updated_at"] = stamp
    return new_row


def _differs(old, new) -> bool:
    if old is None or new is None:
        return old is not new
    return str(old) != str(new)
