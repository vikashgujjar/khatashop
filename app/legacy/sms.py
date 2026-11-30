"""SMS through sms.innuvissolutions.com, with the exact URLs the old Laravel code built.

legacy_api.sms_enabled = false (tests) skips the real call and acts as if the gateway said 200 OK.
"""
from __future__ import annotations

import logging

from ..core import current_app
from .php import HttpResult, http_get

log = logging.getLogger("khatashop.legacy.sms")
BASE = "https://sms.innuvissolutions.com/api/mt/SendSMS"
API_KEY = "pZEWZrUrIkiiol3LlQt19A"
OTP_TEMPLATE = "1707171480205964643"
ORDER_TEMPLATE = "1707175912159862708"
PEID = "1201159133613941153"


def enabled() -> bool:
    return bool(current_app.config["KS"]["legacy_api"].get("sms_enabled", True))


def send_url(url: str) -> HttpResult:
    """Http::get($url). Connection problems raise (Laravel's ConnectionException)."""
    if not enabled():
        log.info("SMS (not sent, sms_enabled is off): %s", url)
        return HttpResult(200, b'{"ErrorCode":"000","ErrorMessage":"Done (test mode)"}')
    return http_get(url, timeout=30)


def send_otp(number: str, text: str, sender: str = "MMDUAD", key_param: str = "APIKey",
             template: str = OTP_TEMPLATE, peid_param: str = "peid") -> bool:
    url = (f"{BASE}?{key_param}={API_KEY}&senderid={sender}&channel=Trans&DCS=0&flashsms=0&number={number}"
           f"&text={text}&route=2&{peid_param}={PEID}&DLTTemplateId={template}")
    return send_url(url).successful()


def send_order(text: str, numbers: str = "918059933801,917357772213") -> HttpResult:
    url = (f"{BASE}?APIKEY={API_KEY}&senderid=MMCON&channel=Trans&DCS=0&flashsms=0&number={numbers}"
           f"&text={text}&route=2&Peid={PEID}&DLTTemplateId={ORDER_TEMPLATE}")
    return send_url(url)
