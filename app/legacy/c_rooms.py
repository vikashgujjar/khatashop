"""RoonsController of the old Laravel app: hotel rooms, the site's menu / orders and feedback. No login."""
from __future__ import annotations

import base64
import random
import shutil
from datetime import datetime, timedelta

from ..utils import now
from . import kernel, phpjson, qb, sms
from .c_customer import AES_IV, AES_KEY, app_url, uploads_dir
from .c_staff import action, each, inp
from .crypto import aes_cbc_encrypt
from .kernel import json, raw
from .php import (PhpError, PhpException, PhpFatal, aes_cbc_decrypt, arith_operand, arr, coalesce, empty, json_decode,
                  loose_eq, php_date, php_round, prop, str_limit, to_number, to_str)
from .validation import validate

C = "RoonsController"


def _now() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


def _decrypt(lreq):
    text = lreq.input("encrypted")
    try:
        data = base64.b64decode(to_str(text), validate=False)
    except ValueError:
        data = b""
    plain = aes_cbc_decrypt(data, AES_KEY, AES_IV)
    return json_decode(plain.decode("utf-8", "replace") if plain is not None else "", True)


def _encrypted(response):
    body = aes_cbc_encrypt(phpjson.dumps(response).encode(), AES_KEY, AES_IV)
    return json({"status": True, "encrypted_data": base64.b64encode(body).decode()})


def _validated(lreq, rules):
    """$request->validate(): None when valid, otherwise Laravel's answer."""
    v = validate(lreq.all(), rules)
    if not v.fails():
        return None
    count = sum(len(m) for m in v.messages().values())
    message = v.first()
    if count > 1:
        message += f" (and {count - 1} more error{'s' if count > 2 else ''})"
    if lreq.expects_json():
        return json({"message": message, "errors": v.messages()}, 422)
    return kernel.redirect(lreq.headers.get("Referer") or lreq.root)


def _room_image(lreq, room_id):
    name = f"uploads/rooms_img/{to_str(room_id)}.jpg"
    return f"{lreq.root}/{name}" if (uploads_dir() / "rooms_img" / f"{to_str(room_id)}.jpg").exists() else None


@action("copyimage", C)
def copyimage(lreq, *_):
    """Copies the pictures of items / categories that were uploaded again under a new id."""
    out = []
    items, categories = qb.table("menu").get(), qb.table("menu_category").get()
    for old in categories:
        new = qb.table("menu_category as MC").where("MC.menu_category_name", old["menu_category_name"]) \
            .where("MC.menu_category_id", "!=", old["menu_category_id"]).latest("MC.menu_category_id") \
            .where("MC.company_detail_id", "2").first()
        if new:
            _copy("category_img", old["menu_category_id"], new["menu_category_id"], out)
    for old in items:
        new = qb.table("menu as M").join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
            .where("M.item_name", old["item_name"]).where("M.item_id", "!=", old["item_id"]).latest("M.item_id") \
            .where("MC.company_detail_id", "2").first()
        if new:
            _copy("item_img", old["item_id"], new["item_id"], out)
    return raw("".join(out))


def _copy(folder, old_id, new_id, out) -> None:
    source = uploads_dir() / folder / f"{old_id}.jpg"
    if source.exists():
        shutil.copyfile(source, uploads_dir() / folder / f"{new_id}.jpg")
        out.append(f"Copied {old_id}.jpg -> {new_id}.jpg <br>")


@action("submitfeedback", C)
def submit_feedback(lreq, *_):
    bad = _validated(lreq, {"name": "required|string", "mobile": "required|string"})
    if bad is not None:
        return bad
    values = {k: inp(lreq, k) for k in ("name", "mobile", "email", "dob", "service", "food", "cost", "ambience", "refer",
                                       "suggestions")}
    values["company_id"] = inp(lreq, "company_detail_id")
    values["created_at"] = _now()
    qb.table("feedback_kp").insertGetId(values)
    return json({"status": True, "message": "Feedback saved successfully", "name": inp(lreq, "name")})


@action("submituser", C)
def submit_user(lreq, *_):
    bad = _validated(lreq, {"name": "required|string", "mobile": "required|string", "organization": "string"})
    if bad is not None:
        return bad
    name, mobile, organization = inp(lreq, "name"), inp(lreq, "mobile"), inp(lreq, "organization")
    user = qb.table("kpusers").where("mobile", mobile).first()
    if user:
        qb.table("kpusers").where("mobile", mobile).update({"name": name, "organization": organization})
        user_id = user["id"]
    else:
        user_id = qb.table("kpusers").insertGetId({"mobile": mobile, "name": name, "organization": organization})
    return json({"status": True, "message": "User saved successfully", "user_id": user_id})


@action("getmenuitems", C)
def get_menu_items(lreq, *_):
    base, folder = app_url(), uploads_dir()
    dummy = base + "/uploads/item_img/skpdummy.jpeg"
    sections = []
    for category in qb.table("menu_category").where("company_detail_id", inp(lreq, "company_detail_id")) \
            .orderBy("menu_category.order", "asc").get():
        items = []
        for item in qb.table("menu").where("menu_category_id", category["menu_category_id"]).get():
            exists = (folder / "item_img" / f"{item['item_id']}.jpg").exists()
            items.append({"item_id": item["item_id"], "name": item["item_name"], "gst": item["item_gst"],
                          "price": item["rate"], "description": item["item_description"],
                          "image": f"{base}/uploads/item_img/{item['item_id']}.jpg" if exists else dummy})
        half = (len(items) + 1) // 2
        left, right = (items[:half], items[half:]) if half else ([], [])
        cat = category["menu_category_id"]
        image = f"{base}/uploads/category_img/{cat}.jpg" if (folder / "category_img" / f"{cat}.jpg").exists() else dummy
        sections.append({"pdf": base + "/uploads/category_img/menupdf.pdf", "title": category["menu_category_name"],
                         "leftItems": left, "rightItems": {"topImage": image, "items": right, "bottomImage": image}})
    return json(sections)


# ------------------------------------------------------------------------------------------ rooms ---

@action("rooms", C)
def rooms(lreq, *_):
    try:
        limit, page = lreq.get("limit", 20), lreq.get("page", 1)
        q = qb.table("rooms").select("id", "title", "description", "price", "image", "features", "amenities", "created_at") \
            .orderBy("id", "DESC")
        search = inp(lreq, "search")
        if not empty(search):
            like = f"%{to_str(search)}%"
            q.where(lambda s: s.where("title", "LIKE", like).orWhere("description", "LIKE", like))
        total = q.count()
        skip = (arith_operand(page, "-") - 1) * arith_operand(limit, "*")
        rows = q.skip(int(skip)).take(int(arith_operand(limit, "*"))).get()
        for room in rows:
            room["image"] = _room_image(lreq, room["id"])
        return json({"status": True, "message": "Rooms fetched successfully", "total": total, "page": int(to_number(page)),
                     "limit": int(to_number(limit)), "data": rows}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"status": False, "message": str(exc)}, 500)


@action("roomDetails", C)
def room_details(lreq, *_):
    room_id = arr(_decrypt(lreq), "id")
    try:
        room = qb.table("rooms").select("id", "title", "description", "price", "image", "features", "amenities",
                                        "created_at").where("id", room_id).first()
        if not room:
            return json({"status": False, "message": "Room not found"}, 404)
        room["image"] = _room_image(lreq, room["id"])
        related = qb.table("rooms").select("id", "title", "price", "image", "features", "amenities") \
            .where("id", "!=", room_id).limit(3).get()
        for r in related:
            r["image"] = _room_image(lreq, r["id"])
        return json({"status": True, "message": "Room details fetched successfully", "data": room, "related_rooms": related}, 200)
    except Exception as exc:  # noqa: BLE001
        return json({"status": False, "message": str(exc)}, 500)


def _booked(room_id, check_in, check_out):
    return qb.table("room_bookings").where("room_id", room_id).where("status", "confirmed") \
        .where(lambda q: q.where("check_in", "<=", check_out).where("check_out", ">=", check_in)).sum("rooms_count")


@action("checkAvailability", C)
def check_availability(lreq, *_):
    v = validate(lreq.all(), {"room_id": "required|integer", "check_in": "required|date",
                              "check_out": "required|date|after_or_equal:check_in", "rooms_needed": "required|integer"})
    if v.fails():
        return json({"status": False, "errors": v.messages()}, 422)
    room = qb.table("rooms").where("id", inp(lreq, "room_id")).first()
    if not room:
        return json({"status": False, "message": "Room not found"}, 404)
    total = prop(room, "total_rooms")
    booked = _booked(inp(lreq, "room_id"), inp(lreq, "check_in"), inp(lreq, "check_out"))
    features = qb.table("rooms_feature").get()
    available = to_number(total) - to_number(booked)
    return json({"status": True, "total_rooms": total, "booked_rooms": booked, "available_rooms": available,
                 "can_book": available >= to_number(inp(lreq, "rooms_needed")), "rooms_feature": features})


def _strtotime(text) -> datetime:
    from .validation import _parse_date
    moment = _parse_date(to_str(text))
    return moment if moment is not None else datetime(1970, 1, 1, 5, 30)


@action("book", C)
def book(lreq, *_):
    payload = _decrypt(lreq)
    room = qb.table("rooms").where("id", arr(payload, "room_id")).first()
    if not room:
        return json({"status": False, "message": "Room not found"}, 404)
    available = to_number(prop(room, "total_rooms")) - to_number(
        _booked(payload["room_id"], arr(payload, "check_in"), arr(payload, "check_out")))
    if loose_eq(available, "0"):
        return json({"status": False, "message": "Room not available"}, 409)
    customer = qb.table("users").where("user_mobile", inp(lreq, "user_mobile")).first()
    if not customer:
        user_id = qb.table("users").insertGetId({k: arr(payload, k) for k in
                                                 ("user_mobile", "user_name", "user_email", "user_address")})
    else:
        qb.table("users").where("id", customer["id"]).update({k: arr(payload, k) for k in
                                                              ("user_name", "user_email", "user_address")})
        user_id = customer["id"]
    otp = random.randint(100000, 999999)
    mobile = arr(payload, "user_mobile")
    expiry = (now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    qb.table("users").where("user_mobile", mobile).update({"user_otp": otp, "otp_expires_at": expiry})
    if not sms.send_otp(to_str(mobile), f"Your One Time Password is {otp} as for phone  {to_str(mobile)}. From MM-EDU"):
        return json({"error": "Failed to send OTP via SMS", "status_code": 503})
    room = qb.table("rooms").where("id", payload["room_id"]).first()
    if not room:
        return json({"status": False, "message": "Room not found"}, 404)
    seconds = int((_strtotime(payload["check_out"]) - _strtotime(payload["check_in"])).total_seconds())
    days = seconds // 86400 if seconds % 86400 == 0 else seconds / 86400
    addons = 0
    if not empty(coalesce(payload, "features")):
        addons = prop(qb.table("rooms_feature").where("id", payload["features"]).first(), "price")
    needed = arr(payload, "rooms_needed")
    total = (to_number(room["price"]) + to_number(addons)) * days * to_number(needed)
    count = int(to_number(needed if needed is not None else 1))
    booking_id = qb.table("room_bookings").insertGetId({
        "room_id": payload["room_id"], "customer_id": user_id, "feature_id": arr(payload, "features"), "status": "pending",
        "check_in": payload["check_in"], "check_out": payload["check_out"], "total_price": total,
        "adults": phpjson.dumps([1] * count), "childs": phpjson.dumps([1] * count), "rooms_count": needed})
    return _encrypted({"success": "Otp Sent successfully", "status_code": 200, "message": "Room booked successfully",
                       "booking_id": booking_id, "room_total": total, "user_id": user_id, "grand_total": total})


@action("LoginVerifyOtp", C)
def login_verify_otp(lreq, *_):
    payload = _decrypt(lreq)
    user = qb.table("users").where("id", arr(payload, "user_id")).limit(1).first()
    if not user:
        return json({"error": "Mobile number not Found.", "status_code": 404}, 404)
    if not loose_eq(user.get("user_otp"), arr(payload, "customer_otp")):
        return json({"error": "Invalid OTP.", "status_code": 401}, 401)
    if _expired(user.get("otp_expires_at")):
        return json({"error": "OTP has expired.", "status_code": 401}, 401)
    raise PhpException("Auth guard [users] is not defined.", "InvalidArgumentException")  # config/auth.php has no such guard


def _expired(value) -> bool:
    if value is None:
        raise PhpFatal("Carbon\\Carbon::greaterThan(): Argument #1 ($date) must be of type DateTimeInterface|string, null given",
                       "TypeError")
    from .m_attendance import parse_dt
    return now().replace(tzinfo=None) > parse_dt(value)


# ------------------------------------------------------------------------------------ site orders ---

@action("place_site_order", C)
def place_site_order(lreq, *_):
    stamp = php_date("M d, Y g:i A", now())
    mobile = inp(lreq, "mobile")
    order_id = qb.table("orders").insertGetId({
        "uid": inp(lreq, "user_id"), "vendor_id": inp(lreq, "vendor_id"), "date_time": inp(lreq, "date_time"),
        "paid_method": inp(lreq, "paid_method"), "order_to": inp(lreq, "order_to"), "address": inp(lreq, "address"),
        "name": inp(lreq, "name"), "mobile": mobile, "grand_total": inp(lreq, "grand_total"),
        "status": phpjson.dumps([{"id": "1", "status": "pending"}]),
        "notes": phpjson.dumps([{"status": "1", "value": "Order Created", "time": stamp}]), "is_confirmed": "1",
        "container_charges": inp(lreq, "container_charges"), "delivery_charge": inp(lreq, "delivery_charge")})
    otp = random.randint(100000, 999999)
    qb.table("orders").where("mobile", mobile).update({
        "user_otp": otp, "otp_expires_at": (now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")})
    subtotal = gst_total = 0
    grand = None
    for item in each(json_decode(inp(lreq, "items"), True)):
        quantity, rate, gst = arr(item, "quantiy"), arr(item, "rate"), arr(item, "item_gst")
        base = arith_operand(quantity, "*", "string") * arith_operand(rate, "*", "string")
        tax = base * _div(arith_operand(gst, "/"), 100)
        subtotal += base
        gst_total += tax
        qb.table("order_items").insert({
            "order_id": order_id, "item_id": arr(item, "item_id"), "item_name": arr(item, "item_name"), "quantity": quantity,
            "rate": rate, "item_gst": gst, "total": rate, "created_at": _now(), "updated_at": _now()})
        grand = subtotal + gst_total
    total, tax = php_round(subtotal, 2), php_round(gst_total, 2)
    container, delivery = _round(inp(lreq, "container_charges")), _round(inp(lreq, "delivery_charge"))
    if grand is None:
        raise PhpError("Undefined variable $grandTotal")
    grand_total = php_round(grand + container + delivery, 2)
    if sms.send_otp(to_str(mobile), f"Your One Time Password is {otp} as for phone  {to_str(mobile)}. From MM-EDU"):
        qb.table("orders").where("order_id", order_id).update({"tax": tax, "grand_total": grand_total, "total": total})
        return json({"status": True, "response": {
            "success": "Otp Sent successfully", "status_code": 200, "message": "Room booked successfully",
            "order_id": order_id, "total": inp(lreq, "total"), "user_id": inp(lreq, "user_id"),
            "grand_total": inp(lreq, "total")}})
    return None


def _div(a, b):
    return a // b if isinstance(a, int) and a % b == 0 else a / b


def _round(value) -> float:
    """round($value, 2) of a request value (null counts as 0, text that is not a number is a TypeError)."""
    if value is None:
        return 0.0
    try:
        return php_round(to_number(value), 2)
    except PhpError:
        raise PhpFatal("round(): Argument #1 ($num) must be of type int|float, string given", "TypeError") from None


SITE_NUMBERS = {"6": "917496932033,919729313110", "9": "918580982133,918059932129,919729313110"}


@action("verify_site_order", C)
def verify_site_order(lreq, *_):
    order_id = inp(lreq, "order_id")
    order = qb.table("orders").where("order_id", order_id).first()
    if not order:
        return json({"error": "Mobile number not Found.", "status_code": 404}, 404)
    if not loose_eq(order["user_otp"], inp(lreq, "customer_otp")):
        return json({"error": "Invalid OTP.", "status_code": 401}, 401)
    if _expired(order["otp_expires_at"]):
        return json({"error": "OTP has expired.", "status_code": 401}, 401)
    qb.table("orders").where("order_id", order_id).update({
        "payment_status": "1", "user_otp": None, "status": phpjson.dumps([{"id": "1", "status": "created"}])})
    names = ", ".join(to_str(i["item_name"]) for i in qb.table("order_items").where("order_id", order_id).get())
    numbers = next((n for v, n in SITE_NUMBERS.items() if loose_eq(order["vendor_id"], v)),
                   "918059930048,919729313110,91 7496933983")
    sms.send_order("MM Continental Food Delivery Order%0ADated:" + _now() + ",%0ACustomer Name: "
                   + str_limit(order["name"], 28, "") + ",%0AOrder ID: " + to_str(order_id) + ",%0AItems: "
                   + str_limit(names, 28, "") + ",%0AAmount: " + to_str(order["grand_total"]) + ",%0AAddress: "
                   + str_limit(order["address"], 28, "") + ".", numbers)
    return json({"status": True, "response": {"message": "OTP verified successfully.", "status_code": 200,
                                              "order_details": order}})
