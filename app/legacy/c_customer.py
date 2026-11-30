"""CustomerController of the old Laravel app (customer mobile app), ported line by line.

Same URLs, same JSON, same database writes, same SMS texts. Quirks of the original are kept on
purpose (the apps were built against them), e.g.:
  * resend_otp needs a login: the controller's auth exception list has "resendOtp", not "ResendOtp"
  * assign_driver always fails: its $orderid argument cannot be resolved from the route
  * place_order returns the order row as it was *before* the totals were written
"""
from __future__ import annotations

import base64
import math
import random
import secrets
import string
from datetime import timedelta
from pathlib import Path

from ..core import current_app
from ..utils import now
from . import eloquent, jwtauth, ldb, phpjson, qb, sms
from .kernel import json, raw, route
from .php import (deg2rad, PhpError, arr, array_push_target, coalesce, empty, http_get, json_decode, php_date, php_round, prop,
                  str_limit, to_float, to_str)
from .validation import validate

GUARD = "customer"
DUMMY_IMAGE = "/uploads/item_img/dummy2025-06-24 at 15.10.23_a2450179.jpg"
GOOGLE_KEY = "AIzaSyDzlCc6dikfkJiu9V-zhhiBT_gEClesCR4"
HOTEL_LAT, HOTEL_LNG = 30.275285, 77.04758
EARTH_RADIUS = 6371
AES_KEY = base64.b64decode("TXlTZWNyZXRLZXkxMjM0NTY3ODkwMTIzNDU2Nzg5MDE=")
AES_IV = base64.b64decode("MTIzNDU2Nzg5MDEyMzQ1Ng==")


# ------------------------------------------------------------------------------------ helpers ---

def app_url() -> str:
    """env('APP_URL')"""
    return current_app.config["KS"]["legacy_api"]["public_base_url"].rstrip("/")


def uploads_dir() -> Path:
    """public_path('uploads/')"""
    return Path(current_app.config["KS"]["uploads"]["base_dir"])


def url(lreq, path: str) -> str:
    """url($path)"""
    return lreq.root + "/" + path.strip("/")


def fail_422(v):
    return json({"message": v.first(), "status_code": 422, "errors": True}, 422)


def me(lreq) -> dict:
    return jwtauth.user(lreq, GUARD)


def where_eq(column: str, value) -> tuple[str, list]:
    """->where(col, value): NULL becomes IS NULL."""
    if value is None:
        return f"{column} IS NULL", []
    return f"{column} = %s", [value]


def haversine(lat_to, lng_to) -> float:
    lat_from, lon_from = deg2rad(HOTEL_LAT), deg2rad(HOTEL_LNG)
    lat_to, lon_to = deg2rad(lat_to), deg2rad(lng_to)
    lat_delta, lon_delta = lat_to - lat_from, lon_to - lon_from
    angle = 2 * math.asin(math.sqrt(math.pow(math.sin(lat_delta / 2), 2) +
                                    math.cos(lat_from) * math.cos(lat_to) * math.pow(math.sin(lon_delta / 2), 2)))
    return EARTH_RADIUS * angle


def loose_eq(a, b) -> bool:
    """PHP 8 ==."""
    if a is None or b is None:
        if isinstance(a, str) or isinstance(b, str):
            return (a or "") == (b or "")
        return not a and not b
    if isinstance(a, (int, float)) and isinstance(b, str) or isinstance(b, (int, float)) and isinstance(a, str):
        num, text = (a, b) if isinstance(a, (int, float)) else (b, a)
        try:
            return float(num) == float(text.strip())
        except ValueError:
            return str(num) == text
    if isinstance(a, str) and isinstance(b, str):
        try:
            return float(a) == float(b)
        except ValueError:
            return a == b
    return a == b


def item_image(item_id) -> str:
    if (uploads_dir() / "item_img" / f"{to_str(item_id)}.jpg").exists():
        return f"{app_url()}/uploads/item_img/{to_str(item_id)}.jpg"
    return app_url() + DUMMY_IMAGE


def menu_closed() -> bool:
    return now().strftime("%H:%M:%S") >= "22:45:00"


def now_text() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------------------- auth & OTP ---

@route("POST", "api/customer/login_with_otp")
def login_with_otp(lreq):
    v = validate(lreq.all(), {"customer_mobile_no": ["required", "numeric", "digits:10"]})
    if v.fails():
        return fail_422(v)
    mobile = lreq.customer_mobile_no
    customer = qb.table("customers").where("customer_mobile_no", mobile).first()
    if not customer:
        qb.table("customers").insert({"customer_mobile_no": mobile})
    otp = random.randint(100000, 999999)
    qb.table("customers").where("customer_mobile_no", mobile).update(
        {"customer_otp": otp, "otp_expires_at": (now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")})
    text = f"Your One Time Password is {otp} as for phone  {to_str(mobile)}. From MM-EDU"
    if sms.send_otp(to_str(mobile), text, sender="MMDUAD", key_param="APIKey"):
        return json({"success": "Otp Sent  successfully", "status_code": 200})
    return json({"error": "Failed to send OTP via SMS", "status_code": 503})


@route("POST", "api/customer/login_verify_otp")
def login_verify_otp(lreq):
    v = validate(lreq.all(), {"customer_mobile_no": ["required", "numeric", "digits:10"],
                              "customer_otp": ["required", "numeric", "digits:6"]})
    if v.fails():
        return fail_422(v)
    customer = eloquent.query("Customer").where("customer_mobile_no", lreq.customer_mobile_no).first()
    if not customer:
        return json({"error": "Mobile number not Found.", "status_code": 404}, 404)

    if loose_eq(lreq.customer_mobile_no, "7357772213") and loose_eq(lreq.customer_otp, "123456"):
        token = jwtauth.issue(GUARD, customer["customer_id"], lreq.url)
        jwtauth.set_user(lreq, GUARD, customer, token)
        return json({"message": "OTP verified successfully.", "token": token,
                     "expires_in": jwtauth.ttl_minutes() * 60, "status_code": 200,
                     "user": eloquent.to_array("Customer", customer)})

    if not loose_eq(customer.get("customer_otp"), lreq.customer_otp):
        return json({"error": "Invalid OTP.", "status_code": 401}, 401)
    expires = customer.get("otp_expires_at")
    if expires not in (None, "") and now().strftime("%Y-%m-%d %H:%M:%S") > str(expires)[:19]:
        return json({"error": "OTP has expired.", "status_code": 401}, 401)

    token = jwtauth.issue(GUARD, customer["customer_id"], lreq.url)
    customer = eloquent.update("Customer", customer, {"customer_otp": None})
    jwtauth.set_user(lreq, GUARD, customer, token)

    distance = 0
    if lreq.lat is not None and lreq.lng is not None:
        distance = haversine(lreq.lat, lreq.lng)

    return json({"message": "OTP verified successfully.", "token": token,
                 "expires_in": jwtauth.ttl_minutes() * 60, "status_code": 200, "distance": distance,
                 "user": eloquent.to_array("Customer", customer)})


@route("POST", "api/customer/resend_otp", guard=GUARD)
def resend_otp(lreq):
    v = validate(lreq.all(), {"customer_mobile_no": ["required", "numeric", "digits:10"]})
    if v.fails():
        return fail_422(v)
    customer = qb.table("customers").where("customer_mobile_no", lreq.customer_mobile_no).first()
    if not customer:
        return json({"error": "Mobile number not registered.", "status_code": 404}, 404)
    otp = random.randint(100000, 999999)
    qb.table("customers").where("customer_mobile_no", lreq.customer_mobile_no).update(
        {"customer_otp": otp, "otp_expires_at": (now() + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")})
    text = f"Your One Time Password is {otp} as for phone  {to_str(customer['customer_mobile_no'])}. From MM-EDU"
    if sms.send_otp(to_str(lreq.customer_mobile_no), text, sender="MMDUAD", key_param="APIKey"):
        return json({"success": "OTP resent successfully.", "status_code": 200})
    return json({"error": "Failed to resend OTP via SMS", "status_code": 503})


@route("POST", "api/customer/logout", guard=GUARD)
def logout(lreq):
    token = jwtauth.token_from(lreq)
    try:
        if not token or not jwtauth.invalidate(token):
            raise PhpError("Token could not be parsed from the request.")
        return json({"success": "User logged out successfully.", "status_code": 200})
    except Exception:  # noqa: BLE001
        return json({"error": "Failed to log out.", "status_code": 500}, 500)


@route("POST", "api/customer/get_distance", guard=GUARD)
def get_distance(lreq):
    v = validate(lreq.all(), {"lat": ["required", "numeric"], "lng": ["required", "numeric"]})
    if v.fails():
        return fail_422(v)
    try:
        geo = _google("https://maps.googleapis.com/maps/api/geocode/json",
                      {"address": "MM Continental Hotel, Mullana, Ambala, Haryana, India", "key": GOOGLE_KEY})
        location = coalesce(geo.json(), "results", 0, "geometry", "location") if not geo.failed() else None
        if geo.failed() or empty(location):
            return json({"message": "Unable to fetch hotel coordinates", "status_code": 500, "errors": True}, 500)
        origin = f"{to_str(location['lat'])},{to_str(location['lng'])}"
        destination = f"{to_str(lreq.lat)},{to_str(lreq.lng)}"
        dist = _google("https://maps.googleapis.com/maps/api/distancematrix/json",
                       {"origins": origin, "destinations": destination, "mode": "walking", "key": GOOGLE_KEY})
        value = coalesce(dist.json(), "rows", 0, "elements", 0, "distance", "value") if not dist.failed() else None
        if dist.failed() or empty(value):
            return json({"message": "Unable to fetch distance from Google API", "status_code": 500, "errors": True}, 500)
        distance = value / 1000
        message = "Distance is greater than 10 km" if distance > 10 else "Distance is within 10 km"
        return json({"message": message, "distance": php_round(distance, 2), "status_code": 200})
    except Exception as exc:  # noqa: BLE001
        return json({"message": "API request failed: " + str(exc), "status_code": 500, "errors": True}, 500)


def _google(endpoint: str, params: dict):
    """Http::timeout(5)->retry(2, 200)->get(): a failed answer is retried, then thrown."""
    result = http_get(endpoint, params, timeout=5, retries=2, retry_sleep_ms=200)
    if result.failed():
        raise PhpError(f"HTTP request returned status code {result.status}")
    return result


# ------------------------------------------------------------------------------------- menu ---

@route("GET", "api/customer/get_menu_category", guard=GUARD)
def get_menu_category(lreq):
    try:
        rows = qb.table("menu_category as MC") \
            .join("menu_revision as MR", "MR.menu_revision_id", "=", "MC.menu_revision_id") \
            .select("MC.menu_category_id as menu_category_id", "MC.menu_category_name",
                    qb.raw(f"concat('{app_url()}','/uploads/category_img/',MC.menu_category_id,'.jpg') as upload_photograph_menu_category")) \
            .where("MC.active", 1).where("MC.company_detail_id", 2).where("MR.set_as_default", "1").get()
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu categories.", "status_code": 500, "message": str(exc)}, 500)


@route("GET", "api/customer/get_all_menu", guard=GUARD)
def get_all_menu(lreq):
    try:
        if menu_closed():
            return json({"success": True, "status_code": 200, "message": "Menu is not available after 10:45 PM.", "data": []}, 200)
        query = qb.table("menu as M") \
            .join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
            .join("menu_revision as MR", "MR.menu_revision_id", "=", "MC.menu_revision_id") \
            .select("M.item_id as menu_id", "M.item_name as item_name", "MC.menu_category_id", "M.rate as rate",
                    "M.item_gst as item_gst", "M.item_id as item_id", "M.item_description as item_description",
                    qb.raw(f"concat('{app_url()}','/uploads/item_img/',M.item_id,'.jpg') as image"), "M.veg as veg") \
            .where("M.active", 1).where("MR.set_as_default", "1").where("MC.company_detail_id", "2")
        if lreq.veg is not None:
            query.where("M.veg", lreq.veg)
        rows = query.get()
        for item in rows:
            item["image"] = item_image(item["item_id"])
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/get_menu_by_category_id", guard=GUARD)
def get_menu_by_category_id(lreq):
    try:
        if menu_closed():
            return json({"success": True, "status_code": 200, "message": "Menu is not available after 10:45 PM.", "data": []}, 200)
        v = validate(lreq.all(), {"menu_category_id": ["required", "numeric"]})
        if v.fails():
            return fail_422(v)
        rows = qb.table("menu as M") \
            .join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
            .select("M.item_id as menu_id", "M.item_name as item_name", "MC.menu_category_id", "M.rate as rate",
                    "M.item_gst as item_gst", "M.item_description as item_description", "M.veg as veg",
                    "M.item_id as item_id", qb.raw(f"concat('{app_url()}','/uploads/item_img/',M.item_id,'.jpg') as image")) \
            .where("M.active", 1).where("M.menu_category_id", lreq.menu_category_id).get()
        for item in rows:
            item["image"] = item_image(item["item_id"])
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/search_items", guard=GUARD)
def search_items(lreq):
    try:
        query = qb.table("menu as M") \
            .join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
            .join("menu_revision as MR", "MR.menu_revision_id", "=", "MC.menu_revision_id") \
            .where("M.active", 1).where("MR.set_as_default", "1").where("MC.company_detail_id", "2") \
            .where("M.item_name", "LIKE", f"%{to_str(lreq.text)}%")
        if lreq.has("filter"):
            query.where("M.veg", lreq.filter)
        rows = query.get()
        for item in rows:
            item["image"] = item_image(item.get("item_id"))
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch orders.", "status_code": 500, "message": str(exc)}, 500)


@route("GET", "api/customer/restaurants", guard=GUARD)
def restaurants(lreq):
    try:
        return json({"success": True, "status_code": 200, "data": qb.table("restaurants as M").select("*").get()}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to get rstaurantsd .", "status_code": 500, "message": str(exc)}, 500)


@route("GET", "api/customer/offers", guard=GUARD)
def offers(lreq):
    try:
        return json({"success": True, "status_code": 200, "data": qb.table("offers as M").select("*").get()}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to get rstaurantsd .", "status_code": 500, "message": str(exc)}, 500)


# --------------------------------------------------------------------------------- profile ---

@route("POST", "api/customer/user_profile", guard=GUARD)
def user_profile(lreq):
    user = eloquent.to_array("Customer", me(lreq))
    user["address"] = qb.table("customer_address").where("customer_id", user["customer_id"]).get()
    return json({"success": True, "status_code": 200, "data": user}, 200)


@route("POST", "api/customer/update_image", guard=GUARD)
def update_image(lreq):
    auth = me(lreq)
    image = lreq.file("image")
    if image is not None and getattr(image, "filename", ""):
        name = _store_public(image, "public/uploads")
        qb.table("customers").where("customer_id", auth["customer_id"]).update({"image": name})
        return json({"data": {"image_name": name, "mime": image.content_type}, "success": True, "status": 200,
                     "message": "updated succesfully"}, 200)
    return json({"error": "Failed to update image.", "status_code": 500}, 500)


def _store_public(file, folder: str) -> str:
    """$file->store($folder, 'public'): a random 40-letter name on the public disk. Returns the file name."""
    from ..core import images
    data = file.read()
    fmt = None
    try:
        fmt = images.identify(data)[0]
    except Exception:  # noqa: BLE001
        fmt = None
    ext = {"JPEG": "jpg", "PNG": "png", "GIF": "gif", "WEBP": "webp", "BMP": "bmp"}.get((fmt or "").upper())
    if not ext:
        ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else "bin"
    name = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(40)) + "." + ext
    target = public_disk() / folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return name


def public_disk() -> Path:
    """Laravel's 'public' disk (storage/app/public)."""
    cfg = current_app.config["KS"]["legacy_api"]
    if cfg.get("public_disk_dir"):
        return Path(cfg["public_disk_dir"])
    return uploads_dir().parent.parent / "storage" / "app" / "public"


@route("POST", "api/customer/update_profile", guard=GUARD)
def update_profile(lreq):
    try:
        customer = me(lreq)
        qb.table("customers").where("customer_id", customer["customer_id"]).update(
            {"customer_name": lreq.customer_name, "customer_email": lreq.customer_email})
        return json({"success": True, "status": 200, "message": "updated succesfully"}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/deleteaccount", guard=GUARD)
def delete_account(lreq):
    customer = me(lreq)
    qb.table("customer_address").where("customer_id", customer["customer_id"]).delete()
    deleted = qb.table("customers").where("customer_id", customer["customer_id"]).delete()
    if deleted:
        return json({"success": "user account deleted successfully", "status_code": 200})
    return raw("", 200)


# -------------------------------------------------------------------------------- addresses ---

ADDRESS_RULES = {k: ["required"] for k in ("customer_address", "lat", "lng", "landmark", "city", "state", "mobile", "name")}


@route("POST", "api/customer/update_address", guard=GUARD)
def update_address(lreq):
    try:
        v = validate(lreq.all(), ADDRESS_RULES)
        if v.fails():
            return fail_422(v)
        qb.table("customer_address").where("customer_address_id", lreq.customer_address_id).update({
            "address_type": lreq.address_type, "customer_address": lreq.customer_address, "lat": lreq.lat,
            "lng": lreq.lng, "landmark": lreq.landmark, "city": lreq.city, "state": lreq.state,
            "mobile": lreq.mobile, "name": lreq.name})
        return json({"success": True, "status_code": 200, "data": ""}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch orders.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/add_address", guard=GUARD)
def add_address(lreq):
    agent = me(lreq)
    try:
        v = validate(lreq.all(), {k: ["required"] for k in ("address_type", "customer_address", "lat", "lng", "city", "state", "name")})
        if v.fails():
            return fail_422(v)
        mobile = lreq.mobile if (lreq.mobile is not None and not empty(lreq.mobile)) else agent["customer_mobile_no"]
        qb.table("customer_address").insert({
            "customer_id": agent["customer_id"], "address_type": lreq.address_type,
            "customer_address": lreq.customer_address, "lat": lreq.lat, "lng": lreq.lng, "landmark": lreq.landmark,
            "city": lreq.city, "state": lreq.state, "mobile": mobile, "name": lreq.name})
        return json({"success": True, "status_code": 200, "data": ""}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to add address.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/list_address", guard=GUARD)
def list_address(lreq):
    agent = me(lreq)
    try:
        rows = qb.table("customer_address as M").select("*").where("M.customer_id", agent["customer_id"]).get()
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to add address.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/delivery_charges", guard=GUARD)
def delivery_charges(lreq):
    agent = me(lreq)
    expected = 0
    try:
        v = validate(lreq.all(), {"address_id": ["required"]})
        if v.fails():
            return fail_422(v)
        address = qb.table("customer_address as M").where("customer_address_id", lreq.input("address_id")).first()
        if address:
            distance = haversine(address["lat"], address["lng"])
            rule = qb.table("delivery_charges").where("to_km", "<=", distance).where("from_km", ">=", distance).first()
            expected = rule["charges"] if rule else "0"
        discount = qb.table("discount").first()
        per = 0
        if discount:
            order_count = qb.table("orders").where("uid", agent["customer_id"]).count()
            if loose_eq(discount.get("first_order_enable"), "1"):
                per = discount["percentage"]
            elif order_count >= 1:
                per = discount["percentage"]
        return json({"success": True, "status_code": 200, "charges": expected, "discount": per}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to add address.", "status_code": 500, "message": str(exc)}, 500)


# ----------------------------------------------------------------------------------- orders ---

@route("POST", "api/customer/order_history", guard=GUARD)
def order_history(lreq):
    try:
        customer = me(lreq)
        rows = qb.table("orders").where("uid", customer["customer_id"]).orderBy("created_at", "desc").get()
        for row in rows:
            row["orders"] = qb.table("order_items").where("order_id", row["order_id"]).get()
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch orders.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/order_details", guard=GUARD)
def order_details(lreq):
    try:
        v = validate(lreq.all(), {"order_id": ["required"]})
        if v.fails():
            return fail_422(v)
        row = qb.table("orders").where("order_id", lreq.order_id).first()
        if row is not None:
            row["orders"] = qb.table("order_items").where("order_id", row["order_id"]).get()
            row["driver"] = qb.table("drivers").where("id", row.get("driver_id")).first()
            row["customer"] = qb.table("customers").where("customer_id", row.get("uid")).first()
        return json({"success": True, "status_code": 200, "data": row}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch orders.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/track_order", guard=GUARD)
def track_order(lreq):
    try:
        v = validate(lreq.all(), {"order_id": ["required"]})
        if v.fails():
            return fail_422(v)
        row = qb.table("orders").select("notes").where("order_id", lreq.order_id).first()
        return json({"success": True, "status_code": 200, "data": row}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to fetch menu.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/cancel_order", guard=GUARD)
def cancel_order(lreq):
    v = validate(lreq.all(), {"order_id": ["required"], "payment_status": ["required"]})
    if v.fails():
        return fail_422(v)
    status = phpjson.dumps([{"id": "1", "status": "cancelled"}])
    changed = qb.table("orders").where("order_id", lreq.order_id).update({"payment_status": lreq.payment_status, "status": status})
    if changed:
        return json({"success": "updated successfully"})
    return json({"success": "error in updating"})


@route("POST", "api/customer/assign_driver", guard=GUARD)
def assign_driver_route(lreq):
    # The Laravel method needs an $orderid argument that this route never provides.
    from . import dispatch
    base = current_app.config["KS"]["legacy_api"].get("laravel_base_path") or ""
    sep = "\\" if "\\" in base else "/"
    controller = sep.join([base, "vendor", "laravel", "framework", "src", "Illuminate", "Routing", "Controller.php"])
    return dispatch.error_page(
        "Too few arguments to function App\\Http\\Controllers\\CustomerController::AssignDriver(), 0 passed in "
        f"{controller} on line 54 and exactly 1 expected", "ArgumentCountError", 500)


def assign_driver(order_id) -> None:
    """CustomerController::AssignDriver(): the nearest driver gets the order."""
    drivers = qb.table("drivers").whereNotNull("lat").where("lat", "!=", "").whereNotNull("lng").where("lng", "!=", "").get()
    for d in drivers:
        d["distance"] = haversine(d["lat"], d["lng"])
    drivers.sort(key=lambda d: d["distance"])  # usort with <=> is stable in PHP 8
    if not drivers:
        raise PhpError("Undefined array key 0")
    qb.table("orders").where("order_id", order_id).update({"driver_id": drivers[0]["id"]})


@route("POST", "api/customer/place_order", guard=GUARD)
def place_order(lreq):
    try:
        encrypted = lreq.input("encrypted_data")
        try:
            raw_bytes = base64.b64decode(to_str(encrypted), validate=False)
        except ValueError:
            raw_bytes = b""
        from .php import aes_cbc_decrypt
        decrypted = aes_cbc_decrypt(raw_bytes, AES_KEY, AES_IV)
        payload = json_decode(decrypted.decode("utf-8", "replace") if decrypted is not None else "false", assoc=True)
        if payload is False:
            payload = None
        paydata = json_decode(arr(payload, "payment_response"), assoc=True)

        customer = me(lreq)
        order_id = None
        subtotal = total_gst = grand_total = 0
        if empty(coalesce(payload, "order_id")):
            order_id = qb.table("orders").insertGetId({
                "uid": customer["customer_id"], "vendor_id": arr(payload, "vendor_id"),
                "date_time": arr(payload, "date_time"), "paid_method": arr(payload, "paid_method"),
                "order_to": arr(payload, "order_to"), "notes": arr(payload, "notes"),
                "address": arr(payload, "address"), "payment_status": arr(payload, "status")})
            orders = json_decode(arr(payload, "orders"), assoc=True)
            payload["orders"] = orders
            if empty(orders):
                return json({"error": "Please add items in the cart", "status_code": 500}, 500)
            for item in orders:
                quantity = coalesce(item, "quantiy")
                rate = arr(item, "rate")
                gst = arr(item, "item_gst")
                base = _mul(quantity, rate)
                gst_amount = base * (to_float(gst) / 100)
                subtotal += base
                total_gst += gst_amount
                arr(item, "item_name")
                qb.table("order_items").insert({
                    "order_id": order_id, "item_id": arr(item, "item_id"), "item_name": arr(item, "item_name"),
                    "quantity": arr(item, "quantiy"), "rate": rate, "item_gst": gst, "total": rate,
                    "created_at": now_text(), "updated_at": now_text()})
            grand_total = subtotal + total_gst

        if coalesce(payload, "order_id") is not None and not empty(payload["order_id"]):
            date = now_text()
            qb.table("bills").insert({
                "order_id": payload["order_id"],
                "bill_no": "BILL-" + to_str(payload["order_id"]).rjust(5, "0"),
                "billing_date": now_text(),
                "subtotal": php_round(arr(payload, "total"), 2),
                "total_gst": php_round(arr(payload, "tax"), 2),
                "grand_total": php_round(arr(payload, "grand_total"), 2),
                "payment_mode": arr(payload, "paid_method"),
                "paid": True, "created_at": now_text(), "updated_at": now_text()})
            if not empty(paydata):
                links = arr(paydata, "paymentLinks")
                values = {
                    "customerEmail": customer["customer_email"], "customerPhone": customer["customer_mobile_no"],
                    "customerId": customer["customer_id"], "statusId": arr(paydata, "statusId"),
                    "status": arr(paydata, "status"), "juspay_id": arr(paydata, "id"),
                    "merchantId": arr(paydata, "merchantId"), "amount": arr(paydata, "amount"),
                    "currency": arr(paydata, "currency"), "dateCreated": arr(paydata, "dateCreated"),
                    "returnUrl": arr(paydata, "returnUrl"), "productId": arr(paydata, "productId"),
                    "paymentLink_mobile": arr(links, "mobile"), "paymentLink_web": arr(links, "web"),
                    "paymentLink_iframe": arr(links, "iframe"), "txnId": arr(paydata, "txnId"),
                    "paymentMethodType": arr(paydata, "paymentMethodType"),
                }
                for n in range(1, 11):
                    values[f"udf{n}"] = arr(paydata, f"udf{n}")
                values.update({"orders_order_id": payload["order_id"], "created_at": now_text(), "updated_at": now_text()})
                qb.table("payment_response").where("orderId", arr(paydata, "orderId")).update(values)

            qb.table("orders").where("order_id", payload["order_id"]).update(
                {"payment_status": arr(payload, "status"), "status": phpjson.dumps([{"id": "1", "status": "created"}])})
            address = qb.table("customer_address").where("customer_address_id", arr(payload, "address")).first()
            items = qb.table("order_items").where("order_id", payload["order_id"]).get()
            names = str_limit(", ".join(to_str(i["item_name"]) for i in items), 28, "")
            customer_address = str_limit(prop(address, "customer_address"), 28, "")
            address_name = str_limit(prop(address, "name"), 28, "")
            amount = arr(paydata, "amount")
            text = (f"MM Continental Food Delivery Order%0ADated:{date},%0ACustomer Name: {address_name},%0A"
                    f"Order ID: {to_str(payload['order_id'])},%0AItems: {names},%0AAmount: {to_str(amount)},%0A"
                    f"Address: {customer_address}.")
            sms.send_order(text)
            template = qb.table("notification_templates").where("slug", "order_created").first()
            if template:
                content = to_str(template["content"])
                for placeholder, value in (("{{user_name}}", customer["customer_name"]),
                                           ("{{order_id}}", payload["order_id"]), ("{{order_total}}", amount)):
                    content = content.replace(placeholder, to_str(value))
                qb.table("notification_logs").insert({"template_id": template["id"], "user_id": customer["customer_id"],
                                                 "payload": content, "status": 1})

        if empty(coalesce(payload, "order_id")):
            order_data = qb.table("orders").where("order_id", order_id).first()
            notes = array_push_target(json_decode(prop(order_data, "notes")))
            notes.append({"status": "1", "value": "Order Pending ", "time": php_date("M d, Y g:i A", now())})
            qb.table("orders").where("order_id", order_id).update({
                "total": arr(payload, "subtotalValue"), "discount": arr(payload, "discount"),
                "delivery_charge": arr(payload, "delivery_charge"), "tax": arr(payload, "tax"),
                "grand_total": arr(payload, "grand_total"), "notes": phpjson.dumps(notes),
                "status": phpjson.dumps([{"id": "1", "status": "pending"}])})
            assign_driver(order_id)
            return json({"success": True, "status_code": 200, "data": order_data}, 200)
        order_data = qb.table("orders").where("order_id", payload["order_id"]).first()
        return json({"success": True, "status_code": 200, "data": order_data}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to place order.", "status_code": 500, "message": str(exc)}, 500)


def _mul(a, b):
    from .php import to_number
    return to_number(a) * to_number(b)


# ---------------------------------------------------------------------------- notifications ---

@route("POST", "api/customer/all_notifications", guard=GUARD)
def all_notifications(lreq):
    agent = me(lreq)
    try:
        rows = qb.table("notification_logs as M") \
            .join("notification_templates as MC", "M.template_id", "=", "MC.id") \
            .select("M.*", "M.payload as description", "MC.title") \
            .where("M.user_id", agent["customer_id"]).where("M.status", "1").get()
        for row in rows:
            row["image"] = url(lreq, "uploads/notifications/" + to_str(row.get("image")))
        return json({"success": True, "status_code": 200, "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"error": "Failed to get notifications.", "status_code": 500, "message": str(exc)}, 500)


@route("POST", "api/customer/testsms", guard=GUARD)
def testsms(lreq):
    items = str_limit("t" + "e" + "s" + "t" * 85, 28, "")
    text = (f"MM Continental Food Delivery Order%0ADated:2025=09-09,%0ACustomer Name: test,%0AOrder ID: 897979,%0A"
            f"Items:{items},%0AAmount:123,%0AAddress: test.")
    result = sms.send_order(text, numbers="917404172002,917357772213")
    return raw(result.body if result else b"", result.status if result else 200)


@route("GET", "api/customer/get_transaction_status", guard=GUARD)
def get_transaction_status(lreq):
    # The original reads "$$request->order_id": PHP turns the whole request into text, finds no variable
    # of that name, and the warning ends in the catch block, which returns it as a normal answer.
    return json({"error": True, "message": "Undefined variable $" + request_as_text(lreq)})


def request_as_text(lreq) -> str:
    """(string) $request: Symfony's Request::__toString()."""
    env = lreq.raw.environ
    headers: dict[str, str] = {}
    for key, value in env.items():
        if key.startswith("HTTP_"):
            headers[key[5:].lower().replace("_", "-")] = value
    if int(env.get("CONTENT_LENGTH") or 0) > 0:
        headers["content-length"] = env.get("CONTENT_LENGTH")
        if env.get("CONTENT_TYPE"):
            headers["content-type"] = env.get("CONTENT_TYPE")
    lines = ""
    if headers:
        width = max(len(k) for k in headers) + 1
        for name in sorted(headers):
            display = "-".join(part[:1].upper() + part[1:] for part in name.split("-"))
            lines += f"{(display + ':').ljust(width)} {headers[name]}\r\n"
    query = env.get("QUERY_STRING") or ""
    uri = env.get("REQUEST_URI") or (env.get("PATH_INFO", "/") + (f"?{query}" if query else ""))
    body = lreq.raw.get_data(as_text=True) if int(env.get("CONTENT_LENGTH") or 0) > 0 else ""
    return f"{lreq.method} {uri} {env.get('SERVER_PROTOCOL', 'HTTP/1.1')}\r\n{lines}\r\n{body}"
