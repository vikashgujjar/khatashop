"""DriverController of the old Laravel app (driver mobile app), ported line by line.

The controller has no auth middleware: every route answers without a token, and the ones that use
the driver then fail the way PHP does ('Attempt to read property "first_name" on null').
Kept on purpose:
  * first login of a new number saves the OTP, then fails (500) building the SMS text
  * deliver_order always fails: it uses $driver without setting it
"""
from __future__ import annotations

import random
from datetime import timedelta

from ..utils import now
from . import dispatch, eloquent, jwtauth, phpjson, qb, sms
from .c_customer import app_url, fail_422, loose_eq
from .kernel import json, raw, route
from .php import PhpError, array_push_target, deg2rad, json_decode, php_date, prop, to_float, to_str
from .validation import validate

GUARD = "driver"
DRIVER_LAT, DRIVER_LNG = 30.248124, 77.050077


def driver(lreq):
    return jwtauth.user(lreq, GUARD)


def _otp_text(otp, mobile) -> str:
    return f"Your One Time Password is {otp} as for phone  {to_str(mobile)}. From MM-EDU"


def _expiry(minutes: int) -> str:
    return (now() + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


def _note(order, text: str):
    notes = array_push_target(json_decode(prop(order, "notes")))
    notes.append({"status": "1", "value": text, "time": php_date("M d, Y g:i A", now())})
    return phpjson.dumps(notes)


def _haversine(lat_to, lng_to) -> float:
    import math
    lat_from, lon_from = deg2rad(DRIVER_LAT), deg2rad(DRIVER_LNG)
    lat_to, lon_to = deg2rad(lat_to), deg2rad(lng_to)
    angle = 2 * math.asin(math.sqrt(math.pow(math.sin((lat_to - lat_from) / 2), 2) +
                                    math.cos(lat_from) * math.cos(lat_to) * math.pow(math.sin((lon_to - lon_from) / 2), 2)))
    return 6371 * angle


@route("POST", "api/driver/login_with_otp")
def login_with_otp(lreq):
    v = validate(lreq.all(), {"mobile": ["required", "numeric", "digits:10"]})
    if v.fails():
        return fail_422(v)
    found = qb.table("drivers").where("mobile", lreq.mobile).first()
    if not found:
        qb.table("drivers").insert({"mobile": lreq.mobile})
    otp = random.randint(100000, 999999)
    qb.table("drivers").where("mobile", lreq.mobile).update({"driver_otp": otp, "otp_expires_at": _expiry(5)})
    if not found:  # "{$customer->mobile}" with no driver found: the warning stops the request
        return dispatch.error_page('Attempt to read property "mobile" on null', "ErrorException", 500)
    if sms.send_otp(to_str(lreq.mobile), _otp_text(otp, found["mobile"])):
        return json({"success": "Otp Sent  successfully", "status_code": 200})
    return json({"error": "Failed to send OTP via SMS", "status_code": 503})


@route("POST", "api/driver/login_verify_otp")
def login_verify_otp(lreq):
    v = validate(lreq.all(), {"mobile": ["required", "numeric", "digits:10"],
                              "driver_otp": ["required", "numeric", "digits:6"]})
    if v.fails():
        return fail_422(v)
    row = eloquent.query("Driver").where("mobile", lreq.mobile).first()
    if not row:
        return json({"error": "Mobile number not Found.", "status_code": 404}, 404)
    if not loose_eq(row.get("driver_otp"), lreq.driver_otp):
        return json({"error": "Invalid OTP.", "status_code": 401}, 401)
    expires = row.get("otp_expires_at")
    if expires not in (None, "") and now().strftime("%Y-%m-%d %H:%M:%S") > str(expires)[:19]:
        return json({"error": "OTP has expired.", "status_code": 401}, 401)
    token = jwtauth.issue(GUARD, row["id"], lreq.url)
    eloquent.update("Driver", row, {"driver_otp": None, "lat": lreq.lat, "lng": lreq.lng})
    return json({"message": "OTP verified successfully.", "token": token, "expires_in": 24 * 60 * 60, "status_code": 200})


@route("POST", "api/driver/resend_otp")
def resend_otp(lreq):
    v = validate(lreq.all(), {"mobile": ["required", "numeric", "digits:10"]})
    if v.fails():
        return fail_422(v)
    found = qb.table("drivers").where("mobile", lreq.mobile).first()
    if not found:
        return json({"error": "Mobile number not registered.", "status_code": 404}, 404)
    otp = random.randint(100000, 999999)
    qb.table("drivers").where("mobile", lreq.mobile).update({"driver_otp": otp, "otp_expires_at": _expiry(1)})
    if sms.send_otp(to_str(lreq.mobile), _otp_text(otp, found["mobile"])):
        return json({"success": "OTP resent successfully.", "status_code": 200})
    return json({"error": "Failed to resend OTP via SMS", "status_code": 503})


@route("POST", "api/driver/logout")
def logout(lreq):
    token = jwtauth.token_from(lreq)
    if token and jwtauth.invalidate(token):
        return json({"success": "driver logged out successfully.", "status_code": 200})
    return json({"error": "Failed to log out.", "status_code": 500}, 500)


@route("GET", "api/driver/get_menu_category")
def get_menu_category(lreq):
    try:
        rows = qb.table("menu_category as MC").select(
            "MC.menu_category_id as menu_category_id", "MC.menu_category_name",
            qb.raw(f"concat('{app_url()}','/uploads/category_img/',MC.menu_category_id,'.jpg') as upload_photograph_menu_category")) \
            .where("MC.active", 1).where("MC.company_detail_id", 1).get()
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu categories.", "status_code": 500, "message": str(exc)}, 500)


@route("GET", "api/driver/get_menu")
def get_menu(lreq):
    try:
        rows = qb.table("menu as M").join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
            .select("M.item_id as menu_id", "M.item_name as item_name", "MC.menu_category_id", "M.rate as rate",
                    "M.item_gst as item_gst", "M.item_description as item_description") \
            .where("M.active", 1).get()
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/driver/update_profile")
def update_profile(lreq):
    try:
        me = driver(lreq)
        v = validate(lreq.all(), {"first_name": ["required"], "last_name": ["required"]})
        if v.fails():
            return fail_422(v)
        changed = qb.table("drivers").where("id", prop(me, "id")).update({
            "first_name": lreq.first_name, "last_name": lreq.last_name, "mobile": lreq.mobile,
            "alternate_mobile": lreq.alternate_mobile, "address": lreq.address, "email": lreq.email})
        if changed:
            return json({"success": True, "status": 200, "message": "updated succesfully"}, 200)
        return raw("", 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu.", "status_code": 500, "message": str(exc)}, 500)


@route("GET", "api/driver/profile")
def profile(lreq):
    return json({"success": True, "status_code": 200, "data": eloquent.to_array("Driver", driver(lreq))}, 200)


@route("POST", "api/driver/confirm_pickup")
def confirm_pickup(lreq):
    try:
        me = driver(lreq)
        v = validate(lreq.all(), {"order_id": ["required"]})
        if v.fails():
            return fail_422(v)
        order = qb.table("orders").where("order_id", lreq.order_id).first()
        notes = _note_with(order, lambda: "Order Pickup by driver " + to_str(prop(me, "first_name")))
        changed = qb.table("orders").where("order_id", lreq.order_id).update(
            {"notes": notes, "status": phpjson.dumps([{"id": "1", "status": "pickedup"}])})
        if changed:
            return json({"success": True, "status_code": 200, "data": "", "message": "Order pickedup successfully"}, 200)
        return raw("", 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu.", "status_code": 500, "message": str(exc)}, 500)


def _note_with(order, text_fn):
    """json_decode($order->notes), then the note text (evaluated after the decode, as in PHP), then push."""
    decoded = json_decode(prop(order, "notes"))
    date_now = php_date("M d, Y g:i A", now())
    text = text_fn()
    notes = array_push_target(decoded)
    notes.append({"status": "1", "value": text, "time": date_now})
    return phpjson.dumps(notes)


@route("POST", "api/driver/reject_order")
def reject_order(lreq):
    try:
        me = driver(lreq)
        v = validate(lreq.all(), {"order_id": ["required"]})
        if v.fails():
            return fail_422(v)
        drivers = qb.table("drivers").where("id", "!=", prop(me, "id")).whereNotNull("lat").where("lat", "!=", "") \
            .whereNotNull("lng").where("lng", "!=", "").get()
        if len(drivers) == 0:
            return json({"error": "Drivers not found.Contact restaurant", "status_code": 500}, 200)
        for d in drivers:
            d["distance"] = _haversine(d["lat"], d["lng"])
        drivers.sort(key=lambda d: d["distance"])
        nearest = drivers[0]
        order = qb.table("orders").where("order_id", lreq.order_id).first()
        notes = _note_with(order, lambda: "Order rejected by driver  " + to_str(prop(me, "first_name")))
        qb.table("orders").where("order_id", lreq.order_id).update({"driver_id": nearest["id"], "notes": notes})
        return json({"success": True, "status_code": 200, "data": "", "message": "Order reassigned successfully"}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/driver/deliver_order")
def deliver_order(lreq):
    try:
        v = validate(lreq.all(), {"order_id": ["required"]})
        if v.fails():
            return fail_422(v)
        order = qb.table("orders").where("order_id", lreq.order_id).first()

        def text():
            raise PhpError("Undefined variable $driver")  # $driver is never set in the original

        _note_with(order, text)
        return raw("", 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to deliver order.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/driver/order_details")
def order_details(lreq):
    try:
        driver(lreq)
        row = qb.table("orders").where("order_id", lreq.order_id).first()
        if row is not None:
            row["orders"] = qb.table("order_items").where("order_id", row["order_id"]).get()
        return json({"success": True, "status_code": 200, "data": row}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch orders.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/driver/accept_order")
def accept_order(lreq):
    try:
        me = driver(lreq)
        v = validate(lreq.all(), {"order_id": ["required"]})
        if v.fails():
            return fail_422(v)
        order = qb.table("orders").where("order_id", lreq.order_id).first()
        notes = _note_with(order, lambda: "Order confirmed by driver  " + to_str(prop(me, "first_name")))
        qb.table("orders").where("order_id", lreq.order_id).update({"is_confirmed": 1, "notes": notes})
        return json({"success": True, "status_code": 200, "data": "", "message": "accepted successfully"}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to accept order.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/driver/get_orders")
def get_orders(lreq):
    try:
        me = driver(lreq)
        status = lreq.status
        rows = qb.table("orders as O").leftJoin("customer_address as CA", "CA.customer_address_id", "=", "O.address") \
            .select("O.*", "CA.customer_address as address") \
            .whereRaw("json_contains(`O`.`status`, ?)", [phpjson.dumps({"status": status})]) \
            .where("O.driver_id", prop(me, "id")) \
            .whereDate("O.created_at", now().strftime("%Y-%m-%d")).get()
        for row in rows:
            row["orders"] = qb.table("order_items").where("order_id", row["order_id"]).get()
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch order.", "status_code": 500, "message": str(exc)}, 500)
