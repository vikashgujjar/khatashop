"""JuspayController and PaymentController of the old Laravel app (online payments).

JuspayController (customer app, HDFC SmartGateway through the Juspay SDK) works and is rebuilt fully:
  POST api/customer/initiatePayment, GET|POST api/customer/handleJuspayResponse(1), GET|POST api/UpdateOrderStatus
Routes that never worked in Laravel answer exactly as Laravel did:
  * api/customer/juspayWebhook          - 'Class "App\\Http\\Controllers\\Log" not found'
  * api/customer/success_payments|failed_payments - the methods do not exist
  * PaymentController (room bookings)   - config/hdfc.php does not exist, so its HdfcPaymentService
                                           cannot be built (TypeError); paymentResponse1 does not exist
  * /payment/... web routes             - POST needs a CSRF token (419), GET hits the same TypeError
"""
from __future__ import annotations

import base64
import json as _json
import re
import time
from pathlib import Path

from ..core import current_app
from ..utils import now
from . import dispatch, juspay, phpjson, qb
from .c_customer import AES_IV, AES_KEY, uploads_dir
from .crypto import aes_cbc_encrypt
from .kernel import json, raw, route
from .php import PhpError, aes_cbc_decrypt, arr, coalesce, empty, http_request, json_decode, to_str

BASE_URL = "https://smartgateway.hdfc.bank.in"
MERCHANT_ID = "55680"
KEY_ID = "key_85159d5d6343428db89b2007cf9432fb"


def public_path(name: str) -> Path:
    """public_path($name): Laravel's public folder (where uploads/ is)."""
    return uploads_dir().parent / name


def _keys() -> tuple[str, str]:
    private = public_path("privateKey.pem")
    public = public_path(f"{KEY_ID}.pem")
    for p in (private, public):
        if not p.is_file():
            raise PhpError(f"file_get_contents({p}): Failed to open stream: No such file or directory")
    return public.read_text(encoding="utf-8"), private.read_text(encoding="utf-8")


def _jwt() -> juspay.JuspayJWT:
    public, private = _keys()
    return juspay.JuspayJWT(KEY_ID, public, private)


def uniqid(prefix: str = "") -> str:
    """PHP uniqid(): seconds and microseconds in hex."""
    t = time.time()
    sec, usec = int(t), int((t - int(t)) * 1_000_000)
    return f"{prefix}{sec:08x}{usec:05x}"


def _decrypt(text) -> str | None:
    try:
        data = base64.b64decode(to_str(text) or "", validate=False)
    except ValueError:
        data = b""
    out = aes_cbc_decrypt(data, AES_KEY, AES_IV)
    return out.decode("utf-8", "replace") if out is not None else None


def get_order(order_id):
    """JuspayController::getOrder(): the order status, or None when the SDK throws."""
    jwt = _jwt()
    try:
        response = juspay.service_call(BASE_URL, "/v4/order-status", {"order_id": order_id}, jwt, MERCHANT_ID,
                                       "testing-customer-one")
        return juspay.remember(response)
    except juspay.JuspayException:
        return None


# --------------------------------------------------------------------------------- Juspay ---

@route("POST", "api/customer/initiatePayment")
def initiate_payment(lreq):
    decrypted = _decrypt(lreq.input("encrypted_data"))
    payload = json_decode(decrypted if decrypted is not None else "false", assoc=True)
    if payload is False:
        payload = None
    jwt = _jwt()
    order_id = uniqid()
    try:
        params = {"amount": arr(payload, "amount"), "order_id": order_id, "merchant_id": MERCHANT_ID,
                  "customer_id": lreq.input("email"), "payment_page_client_id": "testsmartgateway",
                  "action": "paymentPage", "return_url": "https://api.khatashop.com/api/customer/handleJuspayResponse"}
        response_data = juspay.service_call(BASE_URL, "/v4/session", params, jwt, MERCHANT_ID, lreq.input("email"))
        session = juspay.remember(response_data)
        qb.table("payment_response").insert({
            "orders_order_id": arr(payload, "order_id"), "status": "INITIATED", "merchantId": "55680",
            "amount": arr(payload, "amount"), "orderId": arr(session, "orderId"),
            "created_at": now().strftime("%Y-%m-%d %H:%M:%S"), "updated_at": now().strftime("%Y-%m-%d %H:%M:%S")})
        if arr(session, "status") == "NEW":
            response = {"orderId": arr(session, "orderId"), "id": arr(session, "id"), "status": arr(session, "status"),
                        "paymentLinks": arr(session, "paymentLinks"), "sdkPayload": arr(session, "sdkPayload")}
        else:
            response = {"message": "session status: " + to_str(arr(session, "status"))}
    except juspay.JuspayException as exc:
        code = exc.http_code
        if not isinstance(code, int) or code < 100 or code >= 600:
            return dispatch.error_page(f'The HTTP status code "{code}" is not valid.', "InvalidArgumentException", 500)
        return json({"success": False, "message": exc.error_message, "status": exc.error_code}, code)
    # The original echoes the JSON and returns nothing: an empty Laravel response with that text in front.
    return raw(phpjson.dumps(response), 200, "text/html; charset=UTF-8")


@route(["GET", "POST"], "api/customer/handleJuspayResponse1")
def handle_response1(lreq):
    _keys()
    order = get_order(lreq.input("order_id"))
    if not order:
        return json({"status": False, "message": "Order not found or SDK error"}, 404)
    return json({"encrypted_data": phpjson.dumps(order)})


@route(["GET", "POST"], "api/customer/handleJuspayResponse")
def handle_response(lreq):
    encrypted = (lreq.input("order_id") or "")
    encrypted = to_str(encrypted).replace(" ", "+")
    prefix = "" if re.fullmatch(r"[A-Za-z0-9+/]*={0,2}", encrypted) and len(encrypted.rstrip("=")) % 4 != 1 \
        else "Invalid base64 data!"
    order_id = _decrypt(encrypted)
    order_id = order_id if order_id is not None else False
    _keys()
    order, response = None, None
    for _attempt in range(15):
        order = get_order(order_id)
        if order:
            response = dict(order)
            if not empty(response):
                break
        time.sleep(0.5)
    if not order or empty(response):
        resp = json({"status": False, "message": "Order not found or SDK error after 15 attempts"}, 404)
    else:
        encrypted_out = base64.b64encode(aes_cbc_encrypt(phpjson.dumps(response).encode(), AES_KEY, AES_IV)).decode()
        resp = json({"status": True, "encrypted_data": encrypted_out})
    if prefix:
        resp.set_data(prefix.encode() + resp.get_data())
    return resp


@route(["GET", "POST"], "api/UpdateOrderStatus")
def update_order_status(lreq):
    pending = qb.table("orders").join("payment_response", "payment_response.orders_order_id", "=", "orders.order_id") \
        .where("orders.payment_status", "2").where("payment_response.status", "!=", "CHARGED") \
        .select("orders.*", "payment_response.status as payment_gateway_status",
                "payment_response.created_at as payment_response_time", "payment_response.orderId as juspay_orderid").get()
    self_url = current_app.config["KS"]["legacy_api"].get("self_base_url") or "https://api.khatashop.com"
    for order in pending:
        juspay_order_id = order["juspay_orderid"]
        result = http_request("POST", self_url.rstrip("/") + "/api/customer/handleJuspayResponse1",
                              headers={"Content-Type": "application/json"},
                              data=phpjson.dumps({"order_id": juspay_order_id}).encode(), timeout=30)
        api_response = result.json() if result.successful() else []
        if api_response is not None and not empty(api_response):
            data = json_decode(arr(api_response, "encrypted_data"), assoc=True)
            status = coalesce(data, "status")
            if status == "CHARGED":
                qb.table("orders").where("order_id", order["order_id"]).update(
                    {"payment_status": 1, "status": phpjson.dumps([{"id": "1", "status": "created"}])})
                links = arr(data, "paymentLinks")
                values = {"statusId": arr(data, "statusId"), "status": arr(data, "status"), "juspay_id": arr(data, "id"),
                          "merchantId": arr(data, "merchantId"), "amount": arr(data, "amount"),
                          "currency": arr(data, "currency"), "dateCreated": arr(data, "dateCreated"),
                          "returnUrl": arr(data, "returnUrl"), "productId": arr(data, "productId"),
                          "paymentLink_mobile": arr(links, "mobile"), "paymentLink_web": arr(links, "web"),
                          "paymentLink_iframe": arr(links, "iframe"), "txnId": arr(data, "txnId"),
                          "paymentMethodType": arr(data, "paymentMethodType")}
                for n in range(1, 11):
                    values[f"udf{n}"] = arr(data, f"udf{n}")
                qb.table("payment_response").where("orderId", juspay_order_id).update(values)
    return json({"status": True, "message": "Order updated successfully"}, 200)


@route("POST", "api/customer/juspayWebhook")
def juspay_webhook(lreq):
    return dispatch.error_page('Class "App\\Http\\Controllers\\Log" not found', "Error", 500)


@route("GET", "api/customer/success_payments")
def success_payments(lreq):
    return _missing_method("JuspayController", "success_payments")


@route("GET", "api/customer/failed_payments")
def failed_payments(lreq):
    return _missing_method("JuspayController", "failed_payments")


def _missing_method(controller: str, method: str):
    return dispatch.error_page(f"Method App\\Http\\Controllers\\{controller}::{method} does not exist.",
                               "BadMethodCallException", 500)


# ---------------------------------------------------------- PaymentController (room bookings) ---

def _no_hdfc_config(lreq, **_params):
    return dispatch.error_page("Cannot assign null to property App\\Services\\HdfcPaymentService::$baseUrl of type string",
                               "TypeError", 500)


route("POST", "api/payment/initiate")(_no_hdfc_config)
route("POST", "api/payment/response")(_no_hdfc_config)
route("GET", "api/payment/status/{order_id}")(_no_hdfc_config)
route(["GET", "POST"], "api/payment/response/{order_id}")(_no_hdfc_config)


@route(["GET", "POST"], "api/payment/response1/{order_id}")
def payment_response1(lreq, **_params):
    return _missing_method("PaymentController", "paymentResponse1")


def _web_payment(lreq, **_params):
    """routes/web.php payment routes: the web group checks a CSRF token on POST first."""
    if lreq.method == "POST":
        return dispatch.error_page("CSRF token mismatch.", "Symfony\\Component\\HttpKernel\\Exception\\HttpException",
                                   419, http_exception=True)
    return _no_hdfc_config(lreq)


route("POST", "payment/initiate")(_web_payment)
route(["GET", "POST"], "payment/response")(_web_payment)
route(["GET", "POST"], "payment/response/{order_id}")(_web_payment)
