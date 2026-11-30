"""Compares the 22 customer app APIs of Laravel and Python and writes an HTML report with both answers.

Runs on two fresh copies of the local database, never on the real one. The SMS gateway is replaced by a stub on
both sides (outside the project code), so no message is sent and the SMS texts can be compared too. Uploaded
pictures go to a temporary folder. Google (get_distance) is really called by both.

    python tests/customer_api_report.py            -> reports/customer_api_comparison.html
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import legacy_compare as lc  # noqa: E402

NUMBER, NUMBER_SMS_FAILS = "9000000003", "9000000002"
# PHP on Windows has no certificate bundle of its own; without one it cannot call Google (cURL error 60)
CA_BUNDLES = ["C:/Program Files/Git/mingw64/etc/ssl/certs/ca-bundle.crt"]
OUT = lc.ROOT / "reports" / "customer_api_comparison.html"

PHP_ROUTER = r"""<?php
// Laravel's public/index.php with the SMS gateway stubbed and uploads sent to a temporary folder.
$public = getcwd();
$uri = urldecode(parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) ?? '');
if ($uri !== '/' && is_file($public.$uri)) { return false; }
define('LARAVEL_START', microtime(true));
require $public.'/../vendor/autoload.php';
$app = require_once $public.'/../bootstrap/app.php';
$app->booted(function () {
    config(['filesystems.disks.public.root' => getenv('GOLD_DISK')]);
    \Illuminate\Support\Facades\Http::fake(function ($request) {
        if (!str_contains($request->url(), 'sms.innuvissolutions.com')) { return null; }
        file_put_contents(getenv('GOLD_SMS'), $request->url()."\n", FILE_APPEND);
        return \Illuminate\Support\Facades\Http::response('{"ErrorCode":"000"}',
            str_contains($request->url(), 'number=%FAIL%') ? 500 : 200);
    });
});
$kernel = $app->make(Illuminate\Contracts\Http\Kernel::class);
$response = $kernel->handle($request = Illuminate\Http\Request::capture())->send();
$kernel->terminate($request, $response);
"""

PY_WRAPPER = r"""
import os, runpy, sys
root = sys.argv[1]
os.chdir(root); sys.path.insert(0, root)
from app.legacy import php, sms
def fake(url):
    full = php.guzzle_url(url)
    with open(os.environ["GOLD_SMS"], "a", encoding="utf-8") as fh:
        fh.write(full + "\n")
    return php.HttpResult(500 if "number=%FAIL%" in full else 200, b'{"ErrorCode":"000"}')
sms.send_url = fake
sys.argv = ["run.py", "--dev"]
runpy.run_path(os.path.join(root, "run.py"), run_name="__main__")
"""


def start(tmp: Path):
    for d in ("disk_l", "disk_p"):
        (tmp / d).mkdir()
    router = tmp / "router.php"
    router.write_text(PHP_ROUTER.replace("%FAIL%", NUMBER_SMS_FAILS), encoding="utf-8")
    env = dict(os.environ, DB_DATABASE=lc.DB_L, DB_USERNAME="root", DB_PASSWORD="", DB_HOST="127.0.0.1",
               GOLD_SMS=str(tmp / "sms_l.txt"), GOLD_DISK=str(tmp / "disk_l"))
    ca = next((c for c in CA_BUNDLES if c and Path(c).is_file()), None)
    ini = ["-d", f"curl.cainfo={ca}", "-d", f"openssl.cafile={ca}"] if ca else []
    laravel = subprocess.Popen([lc.PHP, *ini, "-S", f"127.0.0.1:{lc.PORT_L}", "-t", str(lc.LARAVEL / "public"), str(router)],
                               cwd=lc.LARAVEL / "public", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cfg = json.loads((lc.ROOT / "db_config.json").read_text(encoding="utf-8-sig"))
    secret, ttl = lc.env_secret()
    cfg["database"].update({"name": lc.DB_P, "user": "root", "password": "", "auto_create_tables": True})
    cfg["app"].update({"port": lc.PORT_P, "host": "127.0.0.1"})
    cfg.setdefault("legacy_api", {}).update({"enabled": False, "jwt_secret": secret, "jwt_ttl": ttl, "sms_enabled": False,
                                            "public_disk_dir": str(tmp / "disk_p"), "laravel_base_path": str(lc.LARAVEL)})
    cfg.setdefault("logging", {})["file"] = str(tmp / "py.log")
    (tmp / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    wrapper = tmp / "wrapper.py"
    wrapper.write_text(PY_WRAPPER.replace("%FAIL%", NUMBER_SMS_FAILS), encoding="utf-8")
    python = subprocess.Popen([sys.executable, str(wrapper), str(lc.ROOT)], cwd=lc.ROOT, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env=dict(os.environ, KHATASHOP_CONFIG=str(tmp / "cfg.json"),
                                                                  GOLD_SMS=str(tmp / "sms_p.txt")))
    return laravel, python


API = [("POST", "login_with_otp", False), ("POST", "login_verify_otp", False), ("POST", "resend_otp", True),
       ("POST", "logout", True), ("GET", "restaurants", True), ("GET", "get_menu_category", True),
       ("GET", "get_all_menu", True), ("POST", "get_menu_by_category_id", True), ("POST", "search_items", True),
       ("POST", "place_order", True), ("POST", "add_address", True), ("POST", "list_address", True),
       ("POST", "get_distance", True), ("POST", "order_history", True), ("POST", "order_details", True),
       ("POST", "update_address", True), ("POST", "track_order", True), ("POST", "user_profile", True),
       ("POST", "update_image", True), ("POST", "update_profile", True), ("GET", "offers", True),
       ("POST", "cancel_order", True)]
METHOD = {name: m for m, name, _ in API}
PORTS = (lc.PORT_L, lc.PORT_P)
DBS = {lc.PORT_L: lc.DB_L, lc.PORT_P: lc.DB_P}
rows: list[dict] = []
tokens: dict = {}


def unhost(body: bytes) -> bytes:
    return re.sub(rb"127\.0\.0\.1:(8010|5010)", b"<HOST>", lc._debug_page(body)).replace(b"ks_gold_laravel", b"<DB>") \
        .replace(b"ks_gold_python", b"<DB>")


def run(api: str, case: str, data=None, token: str | None = "main", per_port=None, method=None, query="", **kw):
    """Sends the request to both servers and records the comparison. per_port(port) gives different data per side."""
    got = {}
    for port in PORTS:
        headers = dict(kw.get("headers") or {})
        headers["Origin"] = "https://app.example"
        if token and tokens.get((port, token)):
            headers["Authorization"] = "Bearer " + tokens[(port, token)]
        body = per_port(port) if per_port else data
        got[port] = lc.send(port, method or METHOD[api], f"api/customer/{api}{query}", body, headers, kw.get("form"), kw.get("files"))
    (s1, h1, b1), (s2, h2, b2) = got[lc.PORT_L], got[lc.PORT_P]
    h1, h2 = ({k.lower(): v for k, v in h.items()} for h in (h1, h2))
    heads = {k: (h1.get(k), h2.get(k)) for k in ("content-type", "cache-control", "access-control-allow-origin")}
    exact = s1 == s2 and unhost(b1) == unhost(b2)
    same = s1 == s2 and lc.mask(b1) == lc.mask(b2)
    head_ok = all(a == b for a, b in heads.values())
    rows.append({"api": api, "case": case, "method": method or METHOD[api], "s1": s1, "s2": s2, "b1": b1, "b2": b2,
                 "request": per_port(lc.PORT_P) if per_port else (data if data is not None else kw.get("form") or (
                     "file upload" if kw.get("files") else None)), "query": query, "exact": exact, "same": same and head_ok,
                 "headers": heads, "head_ok": head_ok})
    return got


def js(got, port):
    return json.loads(got[port][2])


def claims(token: str) -> dict:
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def otp(port, number) -> str:
    return lc.mysql(f"SELECT customer_otp FROM customers WHERE customer_mobile_no='{number}'", DBS[port]).strip()


def notes() -> str:
    return json.dumps([{"status": "0", "value": "Order placed", "time": "Nov 23, 2026 10:00 AM"}])


lc.MASKS.append((re.compile(rb"(?<![A-Za-z0-9])[A-Za-z0-9]{40}[.][a-z]{2,4}"), b"<RANDOM>"))
checks: list[tuple[str, bool, str]] = []


def cases(tmp: Path):
    # ---- every API without a token and with the wrong method
    for m, name, guarded in API:
        if guarded:
            run(name, "no token", {}, token=None)
            run(name, "invalid token", {}, token=None, headers={"Authorization": "Bearer abc.def.ghi"})
        run(name, "wrong method", {} if m == "GET" else None, token=None, method="GET" if m == "POST" else "POST")

    # ---- login
    for label, body in (("empty", {}), ("9 digits", {"customer_mobile_no": "987654321"}),
                        ("letters", {"customer_mobile_no": "98765abcde"}), ("null", {"customer_mobile_no": None}),
                        ("number as integer", {"customer_mobile_no": int(NUMBER)})):
        run("login_with_otp", label, body, token=None)
    run("login_with_otp", "new customer, SMS sent", {"customer_mobile_no": NUMBER}, token=None)
    run("login_with_otp", "same customer again", {"customer_mobile_no": NUMBER}, token=None)
    run("login_with_otp", "SMS gateway fails", {"customer_mobile_no": NUMBER_SMS_FAILS}, token=None)
    run("login_with_otp", "form data", token=None, form={"customer_mobile_no": NUMBER})
    for label, body in (("empty", {}), ("no OTP", {"customer_mobile_no": NUMBER}),
                        ("short OTP", {"customer_mobile_no": NUMBER, "customer_otp": "12"}),
                        ("unknown number", {"customer_mobile_no": "1111122222", "customer_otp": "123456"}),
                        ("wrong OTP", {"customer_mobile_no": NUMBER, "customer_otp": "000001"})):
        run("login_verify_otp", label, body, token=None)
    for db in DBS.values():
        lc.mysql(f"UPDATE customers SET otp_expires_at='2025-01-01 00:00:00', customer_otp=111222 WHERE customer_mobile_no='{NUMBER_SMS_FAILS}'", db)
    run("login_verify_otp", "expired OTP", {"customer_mobile_no": NUMBER_SMS_FAILS, "customer_otp": "111222"}, token=None)
    got = run("login_verify_otp", "correct OTP with location", token=None, per_port=lambda p: {
        "customer_mobile_no": NUMBER, "customer_otp": otp(p, NUMBER), "lat": "30.21", "lng": "77.05"})
    for port in PORTS:
        tokens[(port, "main")] = js(got, port)["token"]
    a, b = (claims(tokens[(p, "main")]) for p in PORTS)
    checks.append(("Login token: same claims in the same order, same user, same lock, same lifetime",
                   list(a) == list(b) and all(a[k] == b[k] for k in ("sub", "prv")) and a["exp"] - a["iat"] == b["exp"] - b["iat"],
                   f"{list(a)} / {list(b)}"))
    got = run("login_verify_otp", "fixed test number", {"customer_mobile_no": "7357772213", "customer_otp": "123456"}, token=None)
    for port in PORTS:
        if got[port][0] == 200:
            tokens[(port, "old")] = js(got, port)["token"]

    # a token made by one side must work on the other
    swapped = {lc.PORT_L: tokens[(lc.PORT_P, "main")], lc.PORT_P: tokens[(lc.PORT_L, "main")]}
    res = {p: lc.send(p, "POST", "api/customer/user_profile", {}, {"Authorization": "Bearer " + swapped[p]}) for p in PORTS}
    checks.append(("Python accepts a token made by Laravel", res[lc.PORT_P][0] == 200, f"HTTP {res[lc.PORT_P][0]}"))
    checks.append(("Laravel accepts a token made by Python", res[lc.PORT_L][0] == 200, f"HTTP {res[lc.PORT_L][0]}"))

    for label, body in (("empty", {}), ("not registered", {"customer_mobile_no": "1111122222"}), ("short", {"customer_mobile_no": "12"}),
                        ("SMS sent", {"customer_mobile_no": NUMBER}), ("SMS gateway fails", {"customer_mobile_no": NUMBER_SMS_FAILS})):
        run("resend_otp", label, body)

    # ---- restaurants, menu, offers
    for name in ("restaurants", "offers", "get_menu_category", "get_all_menu"):
        run(name, "success")
        run(name, "existing customer", token="old")
    for q in ("?veg=1", "?veg=0", "?veg=abc", "?search=pa", "?page=2"):
        run("get_all_menu", "filter " + q, query=q)
    cat = lc.mysql("SELECT menu_category_id FROM menu_category WHERE company_detail_id=2 AND active=1 LIMIT 3", lc.DB_L).split()
    for c in cat:
        run("get_menu_by_category_id", f"category {c}", {"menu_category_id": int(c)})
    for label, body in (("missing", {}), ("text", {"menu_category_id": "abc"}), ("unknown", {"menu_category_id": 999999}),
                        ("veg filter", {"menu_category_id": int(cat[0]), "veg": 1})):
        run("get_menu_by_category_id", label, body)
    for label, body in (("text", {"text": "pa"}), ("no match", {"text": "zzzzqq"}), ("empty", {}), ("filter 1", {"text": "a", "filter": 1}),
                        ("filter 0", {"text": "a", "filter": 0}), ("filter null", {"text": "a", "filter": None}), ("quote", {"text": "a'b"}),
                        ("percent", {"text": "%"}), ("number", {"text": 5})):
        run("search_items", label, body)

    # ---- profile (the OTP is random: the same value is put in both copies)
    for db in DBS.values():
        lc.mysql(f"UPDATE customers SET customer_otp=555555 WHERE customer_mobile_no='{NUMBER}'", db)
    run("user_profile", "new customer")
    run("user_profile", "existing customer", token="old")
    for label, body in (("name and email", {"customer_name": "Gold Name ₹", "customer_email": "gold@example.com"}),
                        ("name only", {"customer_name": "Only Name"}), ("empty", {}), ("long name", {"customer_name": "x" * 300})):
        run("update_profile", label, body)
    run("update_profile", "form data", form={"customer_name": " Form Name ", "customer_email": "f@example.com"})
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    run("update_image", "no image", {})
    run("update_image", "PNG", files={"image": ("me.png", "image/png", png)})
    run("update_image", "text file", files={"image": ("me.txt", "text/plain", b"hello")})
    run("user_profile", "after updates")

    # ---- addresses
    address = {"address_type": "1", "customer_address": "12 Test Street/1", "lat": "30.21", "lng": "77.05", "city": "Mullana",
               "state": "HR", "name": "Gold ₹"}
    run("list_address", "no address yet")
    run("add_address", "empty", {})
    for field in address:
        run("add_address", f"without {field}", {k: v for k, v in address.items() if k != field})
    run("add_address", "success", address)
    run("add_address", "with mobile and landmark", {**address, "mobile": "9999999999", "landmark": "Temple"})
    run("add_address", "form data", form={**address, "address_type": "2", "landmark": ""})
    run("add_address", "address_type as text", {**address, "address_type": "Home"})
    got = run("list_address", "with addresses")
    run("list_address", "existing customer", token="old")
    addr = js(got, lc.PORT_L)["data"][0]["customer_address_id"]
    full = {**address, "customer_address_id": addr, "landmark": "Gate 2", "mobile": "9876500000", "customer_address": "Updated"}
    run("update_address", "empty", {})
    for field in ("customer_address", "landmark", "mobile", "lat"):
        run("update_address", f"without {field}", {k: v for k, v in full.items() if k != field})
    run("update_address", "success", full)
    run("update_address", "unknown address", {**full, "customer_address_id": 99999999})
    run("list_address", "after update")

    # ---- distance (Google)
    for label, body in (("empty", {}), ("text", {"lat": "x", "lng": "y"}), ("near", {"lat": "30.28", "lng": "77.05"}),
                        ("far", {"lat": "28.61", "lng": "77.20"})):
        run("get_distance", label, body)

    # ---- orders
    item = lc.mysql("SELECT item_id, item_name, rate, item_gst FROM menu WHERE active=1 LIMIT 1", lc.DB_L).strip().split("\t")
    line = {"item_id": int(item[0]), "item_name": item[1], "rate": item[2], "item_gst": item[3], "quantiy": 2}
    base = {"vendor_id": 1, "date_time": "2026-11-23 10:00:00", "paid_method": "COD", "order_to": "Home", "notes": notes(),
            "address": addr, "status": "pending", "payment_response": "null", "subtotalValue": "100", "discount": "0",
            "delivery_charge": "10", "tax": "5.5", "grand_total": "115.5"}

    def order(label, payload):
        return run("place_order", label, {"encrypted_data": lc.encrypt_payload(payload)})
    run("place_order", "no data", {})
    run("place_order", "not base64", {"encrypted_data": "zzzz"})
    order("empty cart", {**base, "order_id": "", "orders": "[]"})
    order("item without rate", {**base, "order_id": "", "orders": json.dumps([{"item_id": 1, "item_name": "x", "quantiy": 1}])})
    order("without notes", {**{k: v for k, v in base.items() if k != "notes"}, "order_id": "", "orders": json.dumps([line])})
    got = order("step 1: one item", {**base, "order_id": "", "orders": json.dumps([line])})
    first = js(got, lc.PORT_L)["data"]["order_id"]
    got = order("step 1: two items", {**base, "order_id": "", "orders": json.dumps([line, {**line, "quantiy": "3"}])})
    second = js(got, lc.PORT_L)["data"]["order_id"]
    order("step 2: no payment answer", {**base, "order_id": first, "total": "100", "orders": "[]"})
    for db in DBS.values():
        lc.mysql("INSERT INTO payment_response (orderId) VALUES ('gold_pay_1')", db)
    pay = {"orderId": "gold_pay_1", "statusId": 21, "status": "CHARGED", "id": "ordeh_1", "merchantId": "m1", "amount": 115.5,
           "currency": "INR", "dateCreated": "2026-11-23T04:30:00Z", "returnUrl": "https://x.y/z", "productId": "p",
           "paymentLinks": {"mobile": "https://a/m", "web": "https://a/w", "iframe": "https://a/i"}, "txnId": "t1",
           "paymentMethodType": "UPI", **{f"udf{n}": "" for n in range(1, 11)}}
    order("step 2: paid", {**base, "order_id": second, "total": "100", "status": "1", "orders": "[]", "payment_response": json.dumps(pay)})
    def another():
        done = order("step 1: another order", {**base, "order_id": "", "orders": json.dumps([line])})
        return js(done, lc.PORT_L)["data"]["order_id"]
    order("step 2: payment answer without txnId", {**base, "order_id": another(), "total": "100", "status": "1", "orders": "[]",
                                                  "payment_response": json.dumps({k: v for k, v in pay.items() if k != "txnId"})})
    order("step 2: unknown address", {**base, "order_id": another(), "total": "100", "status": "1", "orders": "[]", "address": 99999999,
                                      "payment_response": json.dumps(pay)})
    mine = f"uid=(SELECT customer_id FROM customers WHERE customer_mobile_no='{NUMBER}')"
    for db in DBS.values():  # every order in the same second: is the order of equal times the same?
        lc.mysql(f"UPDATE orders SET created_at='2026-11-23 10:00:00' WHERE {mine}", db)
    run("order_history", "orders of the same second")
    for db in DBS.values():
        lc.mysql(f"UPDATE orders SET created_at='2026-11-23 10:00:00' + INTERVAL order_id SECOND WHERE {mine}", db)
    run("order_history", "new customer")
    run("order_history", "existing customer", token="old")
    for label, body in (("own order", {"order_id": first}), ("paid order", {"order_id": second}), ("missing", {}),
                        ("unknown", {"order_id": 99999999}), ("text", {"order_id": "abc"})):
        run("order_details", label, body)
        run("track_order", label, body)
    for label, body in (("empty", {}), ("no status", {"order_id": first}), ("no order", {"payment_status": "3"}),
                        ("success", {"order_id": first, "payment_status": "3"}), ("same again", {"order_id": first, "payment_status": "3"}),
                        ("unknown order", {"order_id": 99999999, "payment_status": "3"}), ("text status", {"order_id": second, "payment_status": "failed"})):
        run("cancel_order", label, body)
    run("order_history", "after cancel")
    wide()
    run("logout", "success")
    run("logout", "again with the same token")
    run("user_profile", "after logout")


def make_token(customer_id) -> str:
    """A login token for an existing customer (both copies only), valid on both sides."""
    import hashlib
    import hmac
    enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    stamp = int(time.time()) - 5
    head = enc(b'{"typ":"JWT","alg":"HS256"}')
    body = enc(json.dumps({"iss": "http://x/api/customer/login_verify_otp", "iat": stamp, "exp": stamp + 86400, "nbf": stamp,
                           "jti": f"gold{customer_id}", "sub": str(customer_id),
                           "prv": hashlib.sha1("App{0}Models{0}Customer".format(chr(92)).encode()).hexdigest()}).encode())
    return f"{head}.{body}." + enc(hmac.new(lc.env_secret()[0].encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())


def wide() -> None:
    """Real data: many customers, many orders, every category, common searches."""
    ids = lc.mysql("SELECT customer_id FROM customers ORDER BY RAND(7) LIMIT 40", lc.DB_L).split()
    ids += lc.mysql("SELECT uid FROM orders GROUP BY uid ORDER BY COUNT(*) DESC LIMIT 10", lc.DB_L).split()
    for cid in dict.fromkeys(ids):
        for port in PORTS:
            tokens[(port, "real")] = make_token(cid)
        for name in ("user_profile", "list_address", "order_history"):
            run(name, f"real customer {cid}", token="real")
    for oid in lc.mysql("SELECT order_id FROM orders ORDER BY RAND(11) LIMIT 80", lc.DB_L).split():
        run("order_details", f"real order {oid}", {"order_id": int(oid)})
        run("track_order", f"real order {oid}", {"order_id": int(oid)})
    for cat in lc.mysql("SELECT menu_category_id FROM menu_category", lc.DB_L).split():
        run("get_menu_by_category_id", f"every category: {cat}", {"menu_category_id": int(cat)})
    for text in ("paneer", "dal", "roti", "chicken", "rice", "tea", "soup", "naan", "cake", "ice"):
        run("search_items", f"search {text}", {"text": text})


def sms_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    return [re.sub(r"\d{4}-\d{2}-\d{2}(%20|\+| )\d{2}:\d{2}:\d{2}", "<NOW>", re.sub(r"(?<=is%20)\d{6}", "<OTP>", ln))
            for ln in text.splitlines()]


TABLES = ["customers", "customer_address", "orders", "order_items", "bills", "payment_response", "notification_logs"]


def pretty(body: bytes) -> str:
    try:
        text = json.dumps(json.loads(lc._debug_page(body)), indent=2, ensure_ascii=False)
    except ValueError:
        text = body.decode("utf-8", "replace")
    text = re.sub(r"eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+", "<login token>", text)
    return text if len(text) <= 6000 else text[:6000] + f"\n... ({len(body):,} bytes in total, all compared)"


def write_report() -> None:
    e = html.escape
    out = ["<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Customer API comparison</title><style>"
           "body{font:14px system-ui,sans-serif;margin:24px;color:#1d2330;background:#fff}table{border-collapse:collapse;width:100%}"
           "td,th{border:1px solid #d7dbe3;padding:6px 8px;text-align:left;vertical-align:top}th{background:#f2f4f8}"
           ".ok{color:#11733a;font-weight:600}.bad{color:#b3261e;font-weight:600}pre{background:#f6f7fa;padding:8px;overflow:auto;"
           "max-height:360px;margin:4px 0;white-space:pre-wrap;word-break:break-word}.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}"
           "details{border:1px solid #d7dbe3;border-radius:6px;margin:6px 0;padding:6px 10px}summary{cursor:pointer}</style></head><body>"]
    bad = [r for r in rows if not r["same"]]
    out.append(f"<h1>Customer APIs: Laravel and Python</h1><p>{time.strftime('%d %b %Y %H:%M')} &middot; {len(API)} APIs, {len(rows)} "
               f"requests, <span class='{'bad' if bad else 'ok'}'>{len(bad)} different</span>. Sent to both servers, each on its own copy "
               "of the database. SMS gateway stubbed.</p><h2>Summary</h2><table><tr><th>#</th><th>API</th><th>Method</th><th>Requests</th>"
               "<th>Byte for byte the same</th><th>Same except values that change every time</th><th>Different</th></tr>")
    for i, (m, name, _) in enumerate(API, 1):
        mine = [r for r in rows if r["api"] == name]
        exact = sum(r["exact"] and r["same"] for r in mine)
        diff = sum(not r["same"] for r in mine)
        out.append(f"<tr><td>{i}</td><td><a href='#{name}'>api/customer/{name}</a></td><td>{m}</td><td>{len(mine)}</td><td>{exact}</td>"
                   f"<td>{len(mine) - exact - diff}</td><td class='{'bad' if diff else 'ok'}'>{diff}</td></tr>")
    out.append("</table><p>Values that change every time: login token, current date and time, random picture name.</p><h2>Other checks</h2><table>")
    for label, ok, detail in checks:
        out.append(f"<tr><td>{e(label)}</td><td class='{'ok' if ok else 'bad'}'>{'same' if ok else 'DIFFERENT'}</td><td>{e(detail)}</td></tr>")
    out.append("</table>")
    for m, name, _ in API:
        out.append(f"<h2 id='{name}'>{m} api/customer/{name}</h2>")
        for r in (x for x in rows if x["api"] == name):
            state = "<span class='bad'>DIFFERENT</span>" if not r["same"] else "<span class='ok'>same</span>"
            req = json.dumps(r["request"], ensure_ascii=False) if not isinstance(r["request"], str) else r["request"]
            out.append(f"<details><summary>{state} &middot; {e(r['case'])} &middot; HTTP {r['s1']} / {r['s2']}</summary>"
                       f"<p>{r['method']} api/customer/{name}{e(r['query'])} &middot; request: <code>{e(req[:600])}</code></p>"
                       f"<div class='two'><div><b>Laravel</b><pre>{e(pretty(r['b1']))}</pre></div><div><b>Python</b><pre>{e(pretty(r['b2']))}</pre></div></div>"
                       + ("" if r["head_ok"] else f"<p class='bad'>headers: {e(str(r['headers']))}</p>") + "</details>")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("".join(out) + "</body></html>", encoding="utf-8")


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="ks_customer_"))
    print("Copying the database twice...")
    lc.clone_databases()
    procs = start(tmp)
    try:
        for port in PORTS:
            lc.wait_up(port)
        cases(tmp)
        a, b = sms_lines(tmp / "sms_l.txt"), sms_lines(tmp / "sms_p.txt")
        checks.append((f"SMS requests ({len(a)} on each side): same number, sender, template and text", a == b and bool(a),
                       "" if a == b else next((f"{x} / {y}" for x, y in zip(a, b) if x != y), f"{len(a)} / {len(b)}")))
        for table in TABLES:
            x, y = lc.table_dump(lc.DB_L, table), lc.table_dump(lc.DB_P, table)
            detail = "" if x == y else next((f"{p[:300]} / {q[:300]}" for p, q in zip(x.splitlines(), y.splitlines()) if p != q), "row count")
            checks.append((f"Saved data: table {table}", x == y, detail or f"{len(x.splitlines())} rows"))
        files = [sorted(p.suffix for p in (tmp / d).rglob("*") if p.is_file()) for d in ("disk_l", "disk_p")]
        checks.append(("Uploaded pictures saved", files[0] == files[1], f"{files[0]} / {files[1]}"))
    finally:
        for p in procs:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    write_report()
    for m, name, _ in API:
        mine = [r for r in rows if r["api"] == name]
        ok200 = sum(r["s1"] == 200 for r in mine)
        print(f"{name:26} {len(mine):3} requests ({ok200} with 200), exact {sum(r['exact'] for r in mine):3}, "
              f"different {sum(not r['same'] for r in mine)}")
    for r in rows:
        if not r["same"]:
            m1, m2 = lc.mask(r["b1"]), lc.mask(r["b2"])
            at = next((i for i, (x, y) in enumerate(zip(m1, m2)) if x != y), min(len(m1), len(m2)))
            print(f"DIFF {r['api']} / {r['case']}: {r['s1']} {m1[max(0, at - 80):at + 260]!r}\n     {r['s2']} {m2[max(0, at - 80):at + 260]!r}"
                  f"\n     headers {r['headers'] if not r['head_ok'] else 'same'}")
    for label, ok, detail in checks:
        print("OK  " if ok else "BAD ", label, "" if ok else detail[:700])
    print(f"{len(rows)} requests, {sum(not r['same'] for r in rows)} different; report: {OUT}")


if __name__ == "__main__":
    main()
