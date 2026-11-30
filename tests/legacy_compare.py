"""Compares the old Laravel API with its Python port, request by request and table by table.

Each run makes two fresh copies of the local database (one per side), starts Laravel (php artisan serve)
on one copy and the Python app on the other (forwarding to Laravel switched off), sends both the same
requests and compares status, body and the changed tables. Values that are different by nature
(login tokens, OTPs, "now" timestamps, random file names) are masked before comparing.

    python tests/legacy_compare.py [--only customer] [--keep] [--verbose]

Needs: XAMPP MySQL (root without password), PHP 8.5 in C:\\php85, the Laravel app in ../backend/project.
No SMS is sent: the Python side runs with sms_enabled = false and the Laravel side is only asked
requests that do not send SMS.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LARAVEL = ROOT.parent / "backend" / "project"
MYSQL_BIN = Path(r"C:\xampp\mysql\bin")
PHP = r"C:\php85\php.exe"
SOURCE_DB = "db_api_1208reside_88"
DB_L, DB_P = "ks_gold_laravel", "ks_gold_python"
PORT_L, PORT_P = 8010, 5010
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ------------------------------------------------------------------------------- environment ---

def mysql(sql: str, db: str = "") -> str:
    out = subprocess.run([str(MYSQL_BIN / "mysql.exe"), "-u", "root", "-N", "-B", *( [db] if db else []), "-e", sql],
                         capture_output=True, text=True, encoding="utf-8")
    if out.returncode:
        raise RuntimeError(out.stderr)
    return out.stdout


def clone_databases() -> None:
    dump = Path(tempfile.gettempdir()) / "ks_gold_source.sql"
    with open(dump, "wb") as fh:
        subprocess.run([str(MYSQL_BIN / "mysqldump.exe"), "-u", "root", "--single-transaction", "--routines",
                        SOURCE_DB], stdout=fh, check=True)
    for name in (DB_L, DB_P):
        mysql(f"DROP DATABASE IF EXISTS {name}; CREATE DATABASE {name} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
        with open(dump, "rb") as fh:
            subprocess.run([str(MYSQL_BIN / "mysql.exe"), "-u", "root", name], stdin=fh, check=True)


def env_secret() -> tuple[str, int]:
    env = (LARAVEL / ".env").read_text(encoding="utf-8")
    secret = re.findall(r"^JWT_SECRET=(.*)$", env, re.M)[-1].strip().strip('"')
    ttl = int(re.findall(r"^JWT_TTL=(.*)$", env, re.M)[-1].strip())
    return secret, ttl


def start_laravel():
    env = dict(os.environ, DB_DATABASE=DB_L, DB_USERNAME="root", DB_PASSWORD="", DB_HOST="127.0.0.1")
    return subprocess.Popen([PHP, "artisan", "serve", "--host=127.0.0.1", f"--port={PORT_L}"], cwd=LARAVEL, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def start_python(tmp: Path):
    cfg = json.loads((ROOT / "db_config.json").read_text(encoding="utf-8-sig"))
    secret, ttl = env_secret()
    cfg["database"].update({"name": DB_P, "user": "root", "password": "", "auto_create_tables": True})
    cfg["app"]["port"] = PORT_P
    cfg["app"]["host"] = "127.0.0.1"
    cfg.setdefault("legacy_api", {}).update({"enabled": False, "jwt_secret": secret, "jwt_ttl": ttl, "sms_enabled": False, "pdf_dir": str(tmp / "pdf"),
                                            "laravel_base_path": str(LARAVEL)})
    cfg.setdefault("logging", {})["file"] = str(tmp / "py.log")
    cfg_path = tmp / "gold_config.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    env = dict(os.environ, KHATASHOP_CONFIG=str(cfg_path))
    return subprocess.Popen([sys.executable, "run.py", "--dev"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_up(port: int, path: str = "/unauthenticated") -> None:
    for _ in range(120):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=3)
            return
        except urllib.error.HTTPError:
            return
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    raise RuntimeError(f"server on {port} did not start")


# ---------------------------------------------------------------------------------- requests ---

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def send(port: int, method: str, path: str, data=None, headers=None, form=None, files=None):
    hdrs = {"Accept": "application/json", **(headers or {})}
    body = None
    if files:
        boundary = "----ksgold7MA4YWxkTrZu0gW"
        parts = []
        for k, v in (form or {}).items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        for k, (fname, ctype, content) in files.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'
                         f"Content-Type: {ctype}\r\n\r\n".encode() + content + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        hdrs["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif form is not None:
        body = urllib.parse.urlencode(form).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    elif data is not None:
        body = json.dumps(data).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(f"http://127.0.0.1:{port}/{path.lstrip('/')}", data=body, headers=hdrs, method=method)
    try:
        with OPENER.open(req, timeout=60) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


MASKS = [
    (re.compile(rb"eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"), b"<TOKEN>"),
    (re.compile(rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z"), b"<ISO>"),
    (re.compile(rb"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"), b"<DATETIME>"),
    (re.compile(rb"[A-Za-z]{3} \d{2}, \d{4} \d{1,2}:\d{2} [AP]M"), b"<PHPDATE>"),
    (re.compile(rb"\b[A-Za-z0-9]{40}\.(png|jpg|jpeg|gif|webp)\b"), b"<RANDOM>"),
    (re.compile(rb"127\.0\.0\.1:(8010|5010)"), b"<HOST>"),
    (re.compile(rb"ks_gold_(laravel|python)"), b"<DB>"),
    (re.compile(rb'"otp":\d{4}\b'), b'"otp":0'),
    (re.compile(rb"_\d{1,5}\.pdf"), b"_<N>.pdf"),
]


def mask(body: bytes) -> bytes:
    body = _debug_page(body)
    for rx, repl in MASKS:
        body = rx.sub(repl, body)
    return body


def _debug_page(body: bytes) -> bytes:
    """Laravel's debug error pages carry file paths and a stack trace: compare message + exception only."""
    if not body.startswith(b"{\n") or b'"trace"' not in body:
        return body
    try:
        data = json.loads(body)
    except ValueError:
        return body
    return json.dumps({"message": data.get("message"), "exception": data.get("exception")}).encode()


import urllib.parse  # noqa: E402

# ------------------------------------------------------------------------------- test cases ---

AES_KEY_B64 = "TXlTZWNyZXRLZXkxMjM0NTY3ODkwMTIzNDU2Nzg5MDE="
AES_IV_B64 = "MTIzNDU2Nzg5MDEyMzQ1Ng=="


def encrypt_payload(payload: dict) -> str:
    """openssl_encrypt the way the app does (done with PHP, so both sides get the same bytes)."""
    code = ("$p=file_get_contents('php://stdin');echo base64_encode(openssl_encrypt($p,'AES-256-CBC',"
            f"base64_decode('{AES_KEY_B64}'),OPENSSL_RAW_DATA,base64_decode('{AES_IV_B64}')));")
    return subprocess.run([PHP, "-r", code], input=json.dumps(payload), capture_output=True, text=True).stdout


def customer_cases(ctx):
    """(name, method, path, kwargs, token_key) - token_key picks the login token to send."""
    T = "cust"
    order = ctx["order_id"]
    addr = ctx["address_id"]
    yield "unauth json", "GET", "api/customer/restaurants", {}, None
    yield "unauth redirect", "GET", "api/customer/restaurants", {"headers": {"Accept": "text/html"}}, None
    yield "unauthenticated page", "GET", "unauthenticated", {}, None
    yield "bad token", "GET", "api/customer/restaurants", {"headers": {"Authorization": "Bearer abc.def.ghi"}}, None
    yield "405", "GET", "api/customer/login_with_otp", {}, None
    yield "otp empty", "POST", "api/customer/login_with_otp", {"data": {}}, None
    yield "otp short", "POST", "api/customer/login_with_otp", {"data": {"customer_mobile_no": "987654321"}}, None
    yield "otp letters", "POST", "api/customer/login_with_otp", {"data": {"customer_mobile_no": "98765abcde"}}, None
    yield "otp form empty string", "POST", "api/customer/login_with_otp", {"form": {"customer_mobile_no": "  "}}, None
    yield "verify missing", "POST", "api/customer/login_verify_otp", {"data": {"customer_mobile_no": "7357772213"}}, None
    yield "verify otp short", "POST", "api/customer/login_verify_otp", {"data": {"customer_mobile_no": "7357772213", "customer_otp": "12"}}, None
    yield "verify unknown", "POST", "api/customer/login_verify_otp", {"data": {"customer_mobile_no": "1111122222", "customer_otp": "123456"}}, None
    yield "verify wrong otp", "POST", "api/customer/login_verify_otp", {"data": {"customer_mobile_no": ctx["mobile2"], "customer_otp": "000001"}}, None
    yield "verify test number", "POST", "api/customer/login_verify_otp", {"data": {"customer_mobile_no": "7357772213", "customer_otp": "123456"}}, None
    yield "verify real otp", "POST", "api/customer/login_verify_otp", {"data": {"customer_mobile_no": ctx["mobile2"], "customer_otp": ctx["otp2"], "lat": "30.2", "lng": "77.1"}}, None
    yield "restaurants", "GET", "api/customer/restaurants", {}, T
    yield "offers", "GET", "api/customer/offers", {}, T
    yield "profile", "POST", "api/customer/user_profile", {}, T
    yield "menu categories", "GET", "api/customer/get_menu_category", {}, T
    yield "all menu", "GET", "api/customer/get_all_menu", {}, T
    yield "all menu veg", "GET", "api/customer/get_all_menu?veg=1", {}, T
    yield "menu by cat", "POST", "api/customer/get_menu_by_category_id", {"data": {"menu_category_id": ctx["category_id"]}}, T
    yield "menu by cat missing", "POST", "api/customer/get_menu_by_category_id", {"data": {}}, T
    yield "menu by cat text", "POST", "api/customer/get_menu_by_category_id", {"data": {"menu_category_id": "abc"}}, T
    yield "search", "POST", "api/customer/search_items", {"data": {"text": "pa"}}, T
    yield "search filter", "POST", "api/customer/search_items", {"data": {"text": "a", "filter": 1}}, T
    yield "search filter null", "POST", "api/customer/search_items", {"data": {"text": "a", "filter": None}}, T
    yield "list address", "POST", "api/customer/list_address", {}, T
    yield "order history", "POST", "api/customer/order_history", {}, T
    yield "order details", "POST", "api/customer/order_details", {"data": {"order_id": order}}, T
    yield "order details missing", "POST", "api/customer/order_details", {"data": {}}, T
    yield "order details none", "POST", "api/customer/order_details", {"data": {"order_id": 99999999}}, T
    yield "track order", "POST", "api/customer/track_order", {"data": {"order_id": order}}, T
    yield "delivery charges", "POST", "api/customer/delivery_charges", {"data": {"address_id": addr}}, T
    yield "delivery charges none", "POST", "api/customer/delivery_charges", {"data": {"address_id": 99999999}}, T
    yield "delivery charges missing", "POST", "api/customer/delivery_charges", {"data": {}}, T
    yield "notifications", "POST", "api/customer/all_notifications", {}, T
    yield "assign driver", "POST", "api/customer/assign_driver", {}, T
    yield "add address missing", "POST", "api/customer/add_address", {"data": {"address_type": "Home"}}, T
    yield "add address", "POST", "api/customer/add_address", {"data": {"address_type": "Home", "customer_address": "12 Test Street/1",
        "lat": "30.21", "lng": "77.05", "city": "Mullana", "state": "HR", "name": "Gold Test ₹"}}, T
    yield "add address form", "POST", "api/customer/add_address", {"form": {"address_type": "Work", "customer_address": " Plot 9 ",
        "lat": "30.3", "lng": "77.0", "city": "Ambala", "state": "HR", "name": "Form", "mobile": "9999999999", "landmark": ""}}, T
    yield "update address missing", "POST", "api/customer/update_address", {"data": {"customer_address": "x"}}, T
    yield "update address", "POST", "api/customer/update_address", {"data": {"customer_address_id": addr, "customer_address": "Updated 1",
        "lat": "30.25", "lng": "77.04", "landmark": "Temple", "city": "Mullana", "state": "HR", "mobile": "9876500000", "name": "Upd"}}, T
    yield "update profile", "POST", "api/customer/update_profile", {"data": {"customer_name": "Gold Name", "customer_email": "gold@example.com"}}, T
    yield "cancel order missing", "POST", "api/customer/cancel_order", {"data": {"order_id": order}}, T
    yield "cancel order", "POST", "api/customer/cancel_order", {"data": {"order_id": order, "payment_status": "failed"}}, T
    yield "cancel order none", "POST", "api/customer/cancel_order", {"data": {"order_id": 99999999, "payment_status": "x"}}, T
    yield "place order bad data", "POST", "api/customer/place_order", {"data": {"encrypted_data": "notbase64"}}, T
    yield "place order empty cart", "POST", "api/customer/place_order", {"data": {"encrypted_data": ctx["enc_empty"]}}, T
    yield "place order", "POST", "api/customer/place_order", {"data": {"encrypted_data": ctx["enc_order"]}}, T
    yield "place order missing rate", "POST", "api/customer/place_order", {"data": {"encrypted_data": ctx["enc_badline"]}}, T
    yield "profile after", "POST", "api/customer/user_profile", {}, T
    yield "history after", "POST", "api/customer/order_history", {}, T
    yield "upload image", "POST", "api/customer/update_image", {"files": {"image": ("me.png", "image/png", ctx["png"])}}, T
    yield "upload no image", "POST", "api/customer/update_image", {"data": {}}, T
    yield "transaction status", "GET", "api/customer/get_transaction_status?order_id=1", {}, T
    yield "logout", "POST", "api/customer/logout", {}, T
    yield "after logout", "POST", "api/customer/user_profile", {}, T


def driver_cases(ctx):
    T = "drv"
    order = ctx["drv_order"]
    yield "drv otp missing", "POST", "api/driver/login_with_otp", {"data": {}}, None
    yield "drv otp new number", "POST", "api/driver/login_with_otp", {"data": {"mobile": "9000000077"}}, None
    yield "drv verify wrong", "POST", "api/driver/login_verify_otp", {"data": {"mobile": ctx["drv_mobile"], "driver_otp": "000001"}}, None
    yield "drv verify unknown", "POST", "api/driver/login_verify_otp", {"data": {"mobile": "9000000099", "driver_otp": "123456"}}, None
    yield "drv verify", "POST", "api/driver/login_verify_otp", {"data": {"mobile": ctx["drv_mobile"], "driver_otp": "654321", "lat": "30.22", "lng": "77.06"}}, None
    yield "drv profile", "GET", "api/driver/profile", {}, T
    yield "drv profile no token", "GET", "api/driver/profile", {}, None
    yield "drv menu cat", "GET", "api/driver/get_menu_category", {}, T
    yield "drv menu", "GET", "api/driver/get_menu", {}, T
    yield "drv orders pending", "POST", "api/driver/get_orders", {"data": {"status": "pending"}}, T
    yield "drv orders none", "POST", "api/driver/get_orders", {"data": {}}, T
    yield "drv orders no token", "POST", "api/driver/get_orders", {"data": {"status": "pending"}}, None
    yield "drv order details", "POST", "api/driver/order_details", {"data": {"order_id": order}}, T
    yield "drv accept missing", "POST", "api/driver/accept_order", {"data": {}}, T
    yield "drv accept", "POST", "api/driver/accept_order", {"data": {"order_id": order}}, T
    yield "drv accept no token", "POST", "api/driver/accept_order", {"data": {"order_id": order}}, None
    yield "drv pickup", "POST", "api/driver/confirm_pickup", {"data": {"order_id": order}}, T
    yield "drv pickup none", "POST", "api/driver/confirm_pickup", {"data": {"order_id": 99999999}}, T
    yield "drv reject", "POST", "api/driver/reject_order", {"data": {"order_id": order}}, T
    yield "drv deliver", "POST", "api/driver/deliver_order", {"data": {"order_id": order}}, T
    yield "drv deliver none", "POST", "api/driver/deliver_order", {"data": {"order_id": 99999999}}, T
    yield "drv update profile missing", "POST", "api/driver/update_profile", {"data": {"first_name": "A"}}, T
    yield "drv update profile", "POST", "api/driver/update_profile", {"data": {"first_name": "Ravi", "last_name": "K", "mobile": ctx["drv_mobile"], "email": "r@x.com"}}, T
    yield "drv update profile same", "POST", "api/driver/update_profile", {"data": {"first_name": "Ravi", "last_name": "K", "mobile": ctx["drv_mobile"], "email": "r@x.com"}}, T
    yield "drv logout", "POST", "api/driver/logout", {}, T
    yield "drv logout no token", "POST", "api/driver/logout", {}, None
    yield "drv logout bad token", "POST", "api/driver/logout", {"headers": {"Authorization": "Bearer x.y.z"}}, None


def payment_cases(ctx):
    yield "pay webhook", "POST", "api/customer/juspayWebhook", {"data": {"payment": {"order_id": 1}}}, None
    yield "pay success list", "GET", "api/customer/success_payments", {}, None
    yield "pay failed list", "GET", "api/customer/failed_payments", {}, None
    yield "pay initiate no data", "POST", "api/customer/initiatePayment", {"data": {}}, None
    yield "pay status unknown order", "POST", "api/customer/handleJuspayResponse1", {"data": {"order_id": "gold_no_such_order"}}, None
    yield "pay hdfc initiate", "POST", "api/payment/initiate", {"data": {"amount": 10}}, None
    yield "pay hdfc status", "GET", "api/payment/status/ORD_1", {}, None
    yield "pay hdfc response", "POST", "api/payment/response/ORD_1", {"data": {}}, None
    yield "pay hdfc response1", "GET", "api/payment/response1/ORD_1", {}, None
    yield "pay web post", "POST", "payment/response", {"data": {}}, None
    yield "pay web get", "GET", "payment/response/ORD_1", {}, None
    yield "404 json", "GET", "api/no/such/route", {}, None


def prepare(ctx):
    """Test data that is the same in both copies: a customer with a known OTP, an order, an address."""
    ctx["mobile2"] = "9000000001"
    ctx["otp2"] = "654321"
    for db in (DB_L, DB_P):
        mysql("DELETE FROM customers WHERE customer_mobile_no='9000000001';"
              "INSERT INTO customers (customer_name, customer_email, customer_mobile_no, customer_otp, otp_expires_at, created_at, updated_at) "
              "VALUES ('Gold','g@x.com','9000000001',654321, DATE_ADD(NOW(), INTERVAL 1 DAY), '2025-01-01 10:00:00','2025-01-01 10:00:00');", db)
    ctx["cust_id"] = int(mysql("SELECT customer_id FROM customers WHERE customer_mobile_no='7357772213' LIMIT 1", DB_L).strip())
    ctx["order_id"] = int((mysql(f"SELECT order_id FROM orders WHERE uid={ctx['cust_id']} ORDER BY order_id DESC LIMIT 1", DB_L).strip()
                           or mysql("SELECT order_id FROM orders ORDER BY order_id DESC LIMIT 1", DB_L).strip()))
    a = mysql(f"SELECT customer_address_id FROM customer_address WHERE customer_id={ctx['cust_id']} ORDER BY 1 DESC LIMIT 1", DB_L).strip() \
        or mysql("SELECT customer_address_id FROM customer_address ORDER BY 1 DESC LIMIT 1", DB_L).strip()
    ctx["address_id"] = int(a)
    ctx["category_id"] = int(mysql("SELECT menu_category_id FROM menu_category WHERE company_detail_id=2 AND active=1 LIMIT 1", DB_L).strip())
    item = mysql("SELECT item_id, item_name, rate, item_gst FROM menu WHERE active=1 LIMIT 1", DB_L).strip().split("\t")
    line = {"item_id": int(item[0]), "item_name": item[1], "rate": item[2], "item_gst": item[3], "quantiy": 2}
    base = {"vendor_id": 1, "date_time": "2026-11-21 10:00:00", "paid_method": "COD", "order_to": "Home",
            "notes": json.dumps([{"status": "0", "value": "Order placed", "time": "Nov 21, 2026 10:00 AM"}]),
            "address": ctx["address_id"], "status": "pending", "payment_response": "null", "subtotalValue": "100",
            "discount": "0", "delivery_charge": "10", "tax": "5.5", "grand_total": "115.5"}
    ctx["enc_order"] = encrypt_payload({**base, "order_id": "", "orders": json.dumps([line])})
    ctx["enc_empty"] = encrypt_payload({**base, "order_id": "", "orders": "[]"})
    ctx["enc_badline"] = encrypt_payload({**base, "order_id": "", "orders": json.dumps([{"item_id": 1, "item_name": "x", "quantiy": 1}])})
    room = {"check_in": "2026-12-01", "check_out": "2026-12-02", "user_id": 1, "customer_otp": "1"}
    ctx["enc_room"] = encrypt_payload({"id": 1, "room_id": 1, **room})
    ctx["enc_room0"] = encrypt_payload({"id": 0, "room_id": 0, **room})
    ctx["drv_mobile"] = "9000000055"
    for db in (DB_L, DB_P):
        mysql("DELETE FROM drivers WHERE mobile='9000000055';"
              "INSERT INTO drivers (first_name, last_name, mobile, driver_otp, otp_expires_at, lat, lng, created_at, updated_at) "
              "VALUES ('Gold','Driver','9000000055',654321, DATE_ADD(NOW(), INTERVAL 1 DAY),'30.2','77.0','2025-01-01 10:00:00','2025-01-01 10:00:00');", db)
    drv_id = mysql("SELECT id FROM drivers WHERE mobile='9000000055'", DB_L).strip()
    for db in (DB_L, DB_P):
        mysql("INSERT INTO orders (uid, vendor_id, date_time, paid_method, order_to, notes, address, driver_id, status, created_at) "
              f"VALUES (19, 1, '2026-11-21 10:00:00', 'COD', 'Home', '[]', '279', {drv_id}, "
              """'[{"id":"1","status":"pending"}]', NOW());""", db)
    ctx["drv_order"] = int(mysql("SELECT MAX(order_id) FROM orders", DB_L).strip())
    import base64
    ctx["png"] = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


STAFF = {"admin": 3, "manager": 2, "counter_manager": 4, "store_manager": 5, "waiter": 26, "kitchen": 31,
         "executive": 32, "employee": 41, "coordinator": 96}
STAFF_PASSWORD = "gold1234"


def prepare_staff(ctx):
    """The same password and a distinct e-mail for one user of each role (in the two copies only)."""
    hashed = subprocess.run([PHP, "-r", f"echo password_hash('{STAFF_PASSWORD}', PASSWORD_BCRYPT, ['cost'=>4]);"],
                            capture_output=True, text=True).stdout
    for db in (DB_L, DB_P):
        for role, user_id in STAFF.items():
            mysql(f"UPDATE aspirant_registration SET password='{hashed}', email='gold_{role}@x.com', updated=updated "
                  f"WHERE aspirant_registration_id={user_id};", db)


from legacy_cases_staff import staff_cases  # noqa: E402

TABLES = ["customers", "customer_address", "orders", "order_items", "bills", "payment_response", "notification_logs", "drivers", "menu", "menu_category", "order_status", "leave", "routine_task_status",
          "employee_special_task", "attendances1", "discount", "delivery_charges", "guest", "company_detail", "bill",
          "bill_detail", "table_order", "table_order_detail", "serving_table", "ingredient", "ingredient_category",
          "procurement_note", "procurement_note_detail", "issuing_note", "issuing_note_detail", "consumption_note",
          "consumption_note_detail", "consumption_formula", "vendor", "aspirant_registration", "notification_templates",
          "task", "task_team", "task_message", "task_report", "kpusers", "feedback_kp", "room_bookings"]


RANDOM_COLUMNS = {"customer_otp", "driver_otp", "otp", "password", "forgot_password_otp", "user_otp"}  # random by design


def table_dump(db: str, table: str) -> str:
    try:
        cols = mysql(f"SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='{db}' "
                     f"AND TABLE_NAME='{table}' ORDER BY ORDINAL_POSITION").split()
        if not cols:
            return "(missing)"
        select = ", ".join("'<RANDOM>'" if c in RANDOM_COLUMNS else f"`{c}`" for c in cols)
        out = mysql(f"SELECT {select} FROM `{table}`", db)
    except RuntimeError:
        return "(missing)"
    return mask(out.encode()).decode()


# ------------------------------------------------------------------------------------- main ---

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="leave the servers and copies running")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--only", default="", help="customer, driver, payment, staff (comma separated)")
    ap.add_argument("--name", default="", help="only cases whose name contains this text (and the logins)")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="ks_gold_"))
    print("Copying the database twice...")
    clone_databases()
    ctx: dict = {}
    prepare(ctx)
    prepare_staff(ctx)
    print("Starting Laravel and Python...")
    procs = [start_laravel(), start_python(tmp)]
    fails = 0
    try:
        wait_up(PORT_L)
        wait_up(PORT_P)
        tokens = {}
        import itertools
        groups = {"customer": customer_cases, "driver": driver_cases, "payment": payment_cases, "staff": staff_cases}
        chosen = [g for g in groups if not args.only or g in args.only.split(",")]
        same = 0
        for name, method, path, kw, token_key in itertools.chain(*(groups[g](ctx) for g in chosen)):
            if args.name and args.name not in name and not kw.get("capture"):
                continue
            results = []
            for port in (PORT_L, PORT_P):
                headers = dict(kw.get("headers") or {})
                if token_key and tokens.get((port, token_key)):
                    headers["Authorization"] = "Bearer " + tokens[(port, token_key)]
                status, hdrs, body = send(port, method, path, kw.get("data"), headers, kw.get("form"), kw.get("files"))
                if name == "verify test number" and status == 200:
                    tokens[(port, "cust")] = json.loads(body)["token"]
                if name == "drv verify" and status == 200:
                    tokens[(port, "drv")] = json.loads(body)["token"]
                if kw.get("capture") and status == 200:
                    tokens[(port, kw["capture"])] = json.loads(body)["access_token"]
                results.append((status, hdrs, body))
            (s1, h1, b1), (s2, h2, b2) = results
            ok = s1 == s2 and mask(b1) == mask(b2)
            h1, h2 = ({k.lower(): v for k, v in h.items()} for h in (h1, h2))
            if s1 == s2 >= 400 and b1.startswith(b"<!DOCTYPE") and b2.startswith(b"<!DOCTYPE"):
                ok = True  # HTML error pages: Laravel's debug page shows its own source files
            ctype_ok = (h1.get("content-type") or "").split(";")[0].lower() == (h2.get("content-type") or "").split(";")[0].lower()
            loc_ok = mask((h1.get("location") or "").encode()) == mask((h2.get("location") or "").encode())
            if not (ok and ctype_ok and loc_ok):
                fails += 1
                print(f"  DIFF  {name}: {method} {path}")
                m1, m2 = mask(b1), mask(b2)
                at = next((i for i, (x, y) in enumerate(zip(m1, m2)) if x != y), min(len(m1), len(m2)))
                lo = max(0, at - 120)
                print(f"        laravel {s1} {h1.get('content-type')} ({len(m1)}) @{at} {m1[lo:lo + 420]!r}")
                print(f"        python  {s2} {h2.get('content-type')} ({len(m2)}) @{at} {m2[lo:lo + 420]!r}")
            else:
                same += 1
                if args.verbose:
                    print(f"  same  {name} ({s1}, {len(b1)} bytes) {mask(b1)[:110]!r}")
        print("Comparing tables...")
        for table in TABLES:
            a, b = table_dump(DB_L, table), table_dump(DB_P, table)
            if a != b:
                fails += 1
                la, lb = a.splitlines(), b.splitlines()
                print(f"  DIFF  table {table}: {len(la)} vs {len(lb)} rows")
                for x, y in zip(la, lb):
                    if x != y:
                        print(f"        laravel {x[:300]}\n        python  {y[:300]}")
                        break
                if len(la) != len(lb):
                    print(f"        extra rows: {(la[len(lb):] or lb[len(la):])[:2]}")
            else:
                same += 1
    finally:
        if not args.keep:
            for p in procs:  # the whole tree first: artisan serve's php child would outlive its parent
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    print()
    print(f"{same} identical")
    print("ALL SAME" if not fails else f"{fails} DIFFERENCES")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
