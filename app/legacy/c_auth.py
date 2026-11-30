"""AuthController of the old Laravel app: staff login, tokens, profile and password reset."""
from __future__ import annotations

import logging
import random

from ..core.passwords import checkpw, hash_password
from ..utils import now
from . import eloquent, jwtauth, kernel, m_admin, m_crud, m_dropdown, qb, sms
from .c_customer import app_url
from .c_staff import action, drivers_with_distance, DRIVER_STATUS, indexed_errors, inp, update_order_action
from .kernel import json
from .parray import auth_attr, auth_user
from .php import PhpError, arr, loose_eq, to_str
from .validation import validate

log = logging.getLogger("khatashop.legacy")
C = "AuthController"
MODEL = "Aspirant_registration"

action("updateOrder", C)(update_order_action)


@action("drivers", C)
def drivers(lreq, *_):
    return json(drivers_with_distance(dict(DRIVER_STATUS)))


def _token_answer(token, user):
    return json({"access_token": token, "token_type": "bearer", "expires_in": jwtauth.ttl_minutes() * 60,
                 "user": eloquent.to_array(MODEL, user)})


@action("login", C)
def login(lreq, *_):
    v = validate(lreq.all(), {"email": "required|email", "password": "required|string|min:4"})
    if v.fails():
        return json(v.messages(), 422)
    row = qb.table("aspirant_registration").where("email", inp(lreq, "email")).first()
    stored = to_str(row["password"]) if row else ""
    if not stored or not checkpw(inp(lreq, "password"), stored):
        return json({"error": "Unauthorized"}, 401)
    token = jwtauth.issue("api", row["aspirant_registration_id"], lreq.url)
    jwtauth.set_user(lreq, "api", row, token)
    return _token_answer(token, row)


@action("logout", C)
def logout(lreq, *_):
    jwtauth.invalidate(jwtauth.token_from(lreq))
    return json({"message": "User successfully signed out"})


@action("refresh", C)
def refresh(lreq, *_):
    user = auth_user()
    token = jwtauth.refresh(jwtauth.token_from(lreq), lreq.url)
    return _token_answer(token, user)


USER_TYPES = {"admin": 1, "counter_manager": 2, "employee": 0, "store_manager": 3, "waiter": 4, "kitchen": 5,
              "executive": 6, "manager": 7, "coordinator": 8}


@action("userProfile", C)
def user_profile(lreq, *_):
    controller = lreq.input("controller")
    expected = USER_TYPES.get(controller) if isinstance(controller, str) else None
    user = auth_user()
    if user is None or expected is None or user["user_type"] != expected:
        return json({"message": "Unauthenticated"}, 401)
    return {"logo_url": app_url() + "/uploads/logo/" + to_str(user["company_detail_id"]) + ".png",
            "user": [eloquent.to_array(MODEL, user)]}


def _user_field(lreq):
    field = inp(lreq, "field")
    user = auth_user()
    if user is None:
        raise PhpError("Trying to access array offset on null")
    if field is None:
        return None
    value = user.get(to_str(field))
    return eloquent.iso(value) if to_str(field) in eloquent.MODELS[MODEL]["dates"] else value


@action("get_user_status", C)
def get_user_status(lreq, *_):
    if not loose_eq(inp(lreq, "field"), "password"):
        return json(_user_field(lreq))
    return None


DASHBOARDS = [(1, "admin"), (0, "employee"), (2, "counter_manager"), (3, "store_manager"), (4, "waiter"), (5, "kitchen"),
              (6, "executive"), (7, "manager"), (8, "coordinator")]


@action("get_user_dashboard", C)
def get_user_dashboard(lreq, *_):
    if not loose_eq(inp(lreq, "field"), "password"):
        login_type = _user_field(lreq)
        if inp(lreq, "field") in eloquent.MODELS[MODEL]["dates"] and login_type is not None:
            raise PhpError("Object of class Illuminate\\Support\\Carbon could not be converted to int")
        for code, name in DASHBOARDS:
            if loose_eq(login_type, code):
                return json(name + "/dashboard")
        raise PhpError("Undefined variable $result")
    return None


@action("get_form_option", C)
def get_form_option(lreq, *_):
    return json(m_dropdown.get_dropdown(inp(lreq, "id"), "", inp(lreq, "VL"), inp(lreq, "ID")))


@action("register_form", C)
def register_form(lreq, *_):
    return json(m_admin.field(inp(lreq, "page"), {1: "test"}, "form"))


# register / forgot_password2 / verify_otp need rows in function_field ("aspirant_registration", "generate-otp",
# "forgot-password", "otp_verification") that this installation does not have: they end in field()'s error.

def _form(lreq, page):
    field1 = m_admin.field(page, {1: "test"})
    form = m_crud.get_form_data(lreq, "add", "test", field1)
    v = validate(form["table_field"], form["attr_rule_check"])
    return field1, form, v


def _mail(to, subject):
    log.warning("Legacy e-mail %r to %s is not sent: the old mail views are not part of the Python app", subject, to)


@action("register", C)
def register(lreq, *_):
    field1, form, v = _form(lreq, "aspirant_registration")
    if v.fails():
        return json(indexed_errors(v, field1))
    data = dict(form["table_field"])
    data.pop("password_confirmation", None)
    data["password"] = hash_password(to_str(arr(data, "password")))
    data["otp"] = random.randint(1000, 9999)
    if qb.table("aspirant_registration").insert(data):
        _mail(inp(lreq, "email"), "Registered Successfully")
        return json({"success": "data saved"})
    return kernel.to_response({"status": 401, "message": "Invalid"})


@action("forgot_password", C)
def forgot_password(lreq, param1="", *_):
    field1 = m_admin.field(param1)
    form = m_crud.get_form_data(lreq, "add", "test", field1)
    v = validate(form["table_field"], form["attr_rule_check"])
    if v.fails():
        return json(indexed_errors(v, field1))
    table = form["table_field"]
    if param1 == "generate-otp":
        row = qb.table("aspirant_registration").where("email", arr(table, "email")).first()
        if row and qb.table("aspirant_registration").where("aspirant_registration_id", row["aspirant_registration_id"]) \
                .update({"forgot_password_otp": random.randint(100000, 999999)}):
            _mail(inp(lreq, "email"), "Forgot Password")
            return json({"success": "data saved"})
        return json({"status": 401})
    if param1 == "forgot-password":
        row = qb.table("aspirant_registration").where("email", arr(table, "email")) \
            .where("forgot_password_otp", arr(table, "forgot_password_otp")).first()
        if row and not loose_eq(table["forgot_password_otp"], 0):
            values = dict(table)
            values["forgot_password_otp"] = 0
            values.pop("password_confirmation", None)
            values["password"] = hash_password(to_str(arr(values, "password")))
            if qb.table("aspirant_registration").where("aspirant_registration_id", row["aspirant_registration_id"]) \
                    .update(values):
                _mail(inp(lreq, "email"), "Password has been Reset successfully")
                return json({"success": "data saved"})
        return json({"status": 401})
    return None


def _now() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


def _reset(row, password):
    qb.table("aspirant_registration").where("aspirant_registration_id", row["aspirant_registration_id"]) \
        .update({"password": hash_password(to_str(password)), "forgot_password_otp": None, "updated": _now()})
    return json({"message": "Password reset successful."})


RESET_RULES = {"contact_no": ["required", "numeric", "digits:10"], "otp": "required|numeric",
               "password": "required|string|min:6", "password_confirmation": "required|string|same:password"}


def _by_contact(lreq):
    return qb.table("aspirant_registration").where("contact_no", inp(lreq, "contact_no")).first()


@action("forgotPassword", C)
def forgot_password_otp(lreq, *_):
    if inp(lreq, "param") == "generate_otp":
        v = validate(lreq.all(), {"contact_no": ["required", "numeric", "digits:10"]})
        if v.fails():
            return json({"errors": v.messages()}, 422)
        row = _by_contact(lreq)
        if not row:
            return json({"errors": {"contact_no": "User not found."}}, 404)
        otp = random.randint(100000, 999999)
        qb.table("aspirant_registration").where("aspirant_registration_id", row["aspirant_registration_id"]) \
            .update({"forgot_password_otp": otp, "updated": _now()})
        text = f"Your One Time Password is {otp} as for email  {to_str(row['email'])}. From MM-EDU"
        if sms.send_otp(to_str(inp(lreq, "contact_no")), text):
            return json({"message": "OTP sent successfully.", "otp": otp})
        return json({"errors": "Failed to send OTP via SMS."}, 500)
    v = validate(lreq.all(), RESET_RULES)
    if v.fails():
        return json({"errors": v.messages()}, 422)
    row = _by_contact(lreq)
    if not row:
        return json({"errors": {"contact_no": "User not found."}}, 404)
    if not loose_eq(row["forgot_password_otp"], inp(lreq, "otp")):
        return json({"errors": {"otp": "Invalid OTP."}}, 404)
    return _reset(row, inp(lreq, "password"))


@action("resetPassword", C)
def reset_password(lreq, *_):
    v = validate(lreq.all(), RESET_RULES)
    if v.fails():
        return json({"errors": {k: m[0] for k, m in v.messages().items()}}, 422)
    row = _by_contact(lreq)
    if not row:
        return json({"error": "User not found."}, 404)
    if not loose_eq(row["forgot_password_otp"], inp(lreq, "otp")):
        return json({"error": "Invalid OTP."}, 401)
    return _reset(row, inp(lreq, "password"))


@action("requestOtp", C)
def request_otp(lreq, *_):
    if qb.table("aspirant_registration").where("email", inp(lreq, "email")).update({"otp": random.randint(1000, 9999)}):
        return json({"success": "otp verified"})
    return kernel.to_response({"status": 401, "message": "Invalid"})


@action("verifyOtp", C)
def verify_otp(lreq, *_):
    field1, form, v = _form(lreq, "otp_verification")
    if v.fails():
        return json(indexed_errors(v, field1))
    if qb.table("aspirant_registration").where("email", inp(lreq, "email")).where("otp", inp(lreq, "enterOtp")).count() > 0:
        auth_attr("aspirant_registration_id")
        qb.table("aspirant_registration").where("email", inp(lreq, "email")) \
            .update({"otp": "0", "email_verified_at": _now(), "email_active": "1"})
        return json({"success": "otp verified"})
    return kernel.to_response({"status": 401, "message": "Invalid"})


