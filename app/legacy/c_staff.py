"""The staff controllers of the old Laravel app (Admin, Manager, CounterManager, StoreManager, Coordinator,
Executive, kitchen, Waiter, Aspirant): the actions they share. Actions of a single controller are in
c_staff_*.py; both register themselves with @action and bind() connects them to the routes.

How Laravel reaches an action, kept here:
  1. the controller is constructed first: six of them read auth()->user()->user_type there, so no token
     gives a 500 and a token of another role prints "login" and stops
  2. the auth:api middleware (except for a few method names)
  3. the action; what it returns becomes the response (arrays -> JSON, numbers / null -> text)
"""
from __future__ import annotations

import math

from ..utils import now
from . import dispatch, eloquent, kernel, m_admin, m_attendance, m_crud, m_dashboard, m_dropdown, phpjson, qb
from .kernel import json
from .parray import PhpArray, auth_attr, auth_user, current_request
from .php import (PhpError, PhpException, arr, array_push_target, coalesce, deg2rad, empty, explode, isset, json_decode,
                  loose_eq, php_date, prop, to_str, type_name)
from .validation import validate

# controller => (user type its constructor insists on, methods without auth:api)
LOGIN_FREE = {"login", "register", "request_otp", "register_form"}
CONTROLLERS = {
    "AdminController": ("1", LOGIN_FREE | {"pullData", "getLastInsertedId"}),
    "ManagerController": ("7", LOGIN_FREE),
    "CounterManagerController": ("2", LOGIN_FREE | {"drivers"}),
    "CoordinatorController": ("8", LOGIN_FREE),
    "ExecutiveController": ("6", LOGIN_FREE),
    "AspirantController": ("0", set()),
    "StoreManagerController": (None, LOGIN_FREE),
    "kitchenController": (None, LOGIN_FREE),
    "WaiterController": (None, LOGIN_FREE),
    "MobileAPIController": (None, {"menu_category", "register", "request_otp", "register_form"}),
    "AuthController": (None, {"login", "register", "request_otp", "register_form", "forgot_password", "get_user_dashboard",
                              "get_form_option", "pullData", "getLastInsertedId", "resetPassword", "forgotPassword"}),
    "AttendancePullApiController": (None, None),   # no middleware at all
    "RoonsController": (None, None),
}
ACTIONS: dict = {}


def action(name: str, *controllers):
    """Registers a handler for one action: of every staff controller, or only of those named."""
    def deco(fn):
        for c in controllers or ("*",):
            ACTIONS[(c, name)] = fn
        return fn
    return deco


def bad_method(message: str):
    return PhpException(message, "BadMethodCallException")


def _handler(controller: str, name: str):
    user_type, free = CONTROLLERS[controller]
    fn = ACTIONS.get((controller, name)) or ACTIONS.get(("*", name))

    def handle(lreq, **params):
        if user_type is not None:
            user = auth_user()
            if user is None:
                raise PhpError('Attempt to read property "user_type" on null')
            if not loose_eq(user["user_type"], user_type):
                return kernel.php_exit("login")
        if free is not None and name not in free and auth_user() is None:
            return dispatch.unauthenticated(lreq)
        if fn is None:
            raise bad_method(f"Method App\\Http\\Controllers\\{controller}::{name} does not exist.")
        args = [v for v in params.values() if v is not None]
        return kernel.to_response(fn(lreq, *args))
    return handle


def bind() -> None:
    from .staff_routes import MISSING_METHODS, STAFF_ROUTES
    ported = set()
    for method, uri, controller, name in STAFF_ROUTES:
        known = (controller, name) in ACTIONS or ("*", name) in ACTIONS or (controller, name) in MISSING_METHODS
        if not known:
            UNPORTED.append((method, uri, controller, name))
            continue
        if (controller, name) in MISSING_METHODS:
            ACTIONS.pop((controller, name), None)
            handler = _missing(controller, name)
        else:
            handler = _handler(controller, name)
        kernel.route(method, uri)(handler)
        ported.add((method, uri))


UNPORTED: list = []


def _missing(controller, name):
    saved = ACTIONS.pop(("*", name), None)
    handler = _handler(controller, name)
    if saved is not None:
        ACTIONS[("*", name)] = saved
    return handler


# ------------------------------------------------------------------------------------ helpers ---

def each(value):
    """foreach ($value as ...)"""
    if isinstance(value, dict):
        return list(value.values())
    if isinstance(value, list):
        return value
    raise PhpError(f"foreach() argument must be of type array|object, {type_name(value)} given")


def inp(lreq, key):
    """$request->key"""
    return m_crud.request_get(lreq, key)


def model_user():
    """auth()->user() as it is written to JSON."""
    return eloquent.to_array("Aspirant_registration", auth_user())


def validation_errors(v) -> dict:
    return v.messages()


def now_text() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


def sort_map(sort_data):
    """foreach ($sort_data as $value) { $sort[$value['id']] = $value['value']; }"""
    sort = None
    for value in each(sort_data):
        key = arr(value, "id")
        val = arr(value, "value")
        sort = sort if sort is not None else PhpArray()
        sort[key] = val
    return sort


# ------------------------------------------------------------------------ actions every role has ---

@action("get_form_field")
def get_form_field(lreq, *_):
    return json(m_admin.field(inp(lreq, "page"), inp(lreq, "v1"), inp(lreq, "v2"), {1: "test"}, "form"))


@action("get_search_bar_data")
def get_search_bar_data(lreq, param1="", *_):
    return json(m_admin.field_search_bar(param1))


@action("get_option")
def get_option(lreq, *_):
    page, id_, vl, key = inp(lreq, "page"), inp(lreq, "ID"), inp(lreq, "VL"), inp(lreq, "id")
    sort = sort_map(inp(lreq, "sortData"))
    if sort is None:
        raise PhpError("Undefined variable $sort")
    return json(m_admin.get_option(page, sort, id_, vl, key))


@action("get_form_option")
def get_form_option(lreq, *_):
    return json(m_dropdown.get_dropdown(inp(lreq, "id"), "", inp(lreq, "VL"), inp(lreq, "ID")))


def _table_request(lreq):
    event, search, page, sort_data = (inp(lreq, k) for k in ("event", "search", "page", "sortData"))
    sort = PhpArray()
    if sort_data is not None:
        sort = sort_map(sort_data) or PhpArray()
    page_index, page_size = 0, 10
    sort_id = sort_status = None
    if not loose_eq(event, None):
        page_index, page_size = arr(event, "pageIndex"), arr(event, "pageSize")
        if isset(event, "sortTableId"):
            sort_id, sort_status = event["sortTableId"], arr(event, "sortButtonStatus")
    return page, sort, page_index, page_size, sort_id, sort_status, search


@action("get_table_data")
def get_table_data(lreq, *_):
    return json(m_crud.get_table_data(*_table_request(lreq)))


@action("get_table_data", "AspirantController")
def get_table_data_aspirant(lreq, *_):
    # passes $search where the sort column belongs, so it never searches
    page, sort, page_index, page_size, _a, _b, search = _table_request(lreq)
    return json(m_crud.get_table_data(page, sort, page_index, page_size, search))


@action("get_button_info")
def get_button_info(lreq, *_):
    return json(m_admin.get_button_info(inp(lreq, "page")))


@action("get_sidebar")
def get_sidebar(lreq, *_):
    return json(m_admin.field_side_bar(inp(lreq, "controller"), inp(lreq, "page")))


@action("get_sidebar1")
def get_sidebar1(lreq, *_):
    return json(m_admin.field_side_bar1(inp(lreq, "controller"), inp(lreq, "page")))


@action("get_page_info")
def get_page_info(lreq, *_):
    return json(m_admin.get_page_info(inp(lreq, "controller"), inp(lreq, "page")))


@action("get_page_env")
def get_page_env(lreq, *_):
    return json(m_crud.get_page_env(inp(lreq, "controller"), inp(lreq, "page")))


@action("get_dashboard_data")
def get_dashboard_data(lreq, *_):
    return json(m_dashboard.get_dashboard_data_admin(inp(lreq, "controller"), inp(lreq, "page")))


@action("get_dashboard_data", "ManagerController")
def get_dashboard_data_manager(lreq, *_):
    return m_dashboard.get_dashboard_data_admin(inp(lreq, "controller"), inp(lreq, "page"))


@action("userProfile")
def user_profile(lreq, *_):
    return [model_user()]


@action("get_admission_form")
def get_admission_form(lreq, *_):
    raise bad_method("Call to undefined method App\\Models\\Crud_model::get_admission_form()")


@action("page_action_button")
def page_action_button(lreq, *_):
    return json([m_crud.page_action_button("admin", inp(lreq, "page"), inp(lreq, "action_id"))])


@action("page_action_button_confirm")
def page_action_button_confirm(lreq, *_):
    return json(m_crud.page_action_button_confirm("admin", inp(lreq, "page"), inp(lreq, "action_id")))


@action("delete_data")
def delete_data(lreq, *_):
    return m_crud.delete_data(inp(lreq, "page"), inp(lreq, "v2"))


def _store(lreq, page, v2, first_error_only: bool):
    field1 = m_admin.field(page, "", v2)
    form = m_crud.get_form_data(lreq, v2, "test", field1)
    extra = inp(lreq, "extra_field")
    if extra is not None:
        form["extra_field"] = extra
    v = validate(form["table_field"], form["attr_rule_check"])
    if v.fails():
        if first_error_only:
            return json({"error": {k: m[0] for k, m in v.messages().items()}})
        return json(indexed_errors(v, field1))
    return m_crud.store_data(page, v2, form)


def indexed_errors(v, field1) -> PhpArray:
    """$error[array_search($key, array_column($field1, 'field_id'))] = $messages"""
    ids = [f["field_id"] for f in field1]
    error = PhpArray()
    for key, messages in v.messages().items():
        idx = next((i for i, f in enumerate(ids) if loose_eq(key, f)), False)
        error[idx] = messages
    return error


@action("store_data")
def store_data(lreq, param1="", param2="", *_):
    return _store(lreq, param1, param2, False)


@action("store_data", "AdminController", "ManagerController", "CounterManagerController")
def store_data_admin(lreq, param1="", param2="", *_):
    return _store(lreq, param1, param2, True)


@action("report_pdf")
def report_pdf(lreq, *_):
    note_id = inp(lreq, "production_note_id")
    row = qb.table("production_note as PN") \
        .join("production_note_detail as PND", "PND.production_note_id", "=", "PN.production_note_id") \
        .join("product as P", "P.product_id", "=", "PND.product_id") \
        .select(["PN.production_note_id as abc_index", "PN.production_note_title", "PN.production_note_date",
                 qb.raw("group_concat(concat(P.product_name,'***',PND.product_quantity) separator'|') as product_list"),
                 qb.raw("if(production_note_status=1,'Complete','In Process') as production_note_status")]) \
        .where("PN.production_note_id", note_id).groupBy("PN.production_note_id").first()
    explode("|", prop(row, "product_list"))
    raise PhpException("View [pdf.temp1] not found.", "InvalidArgumentException")  # the tables do not exist in this database


# ------------------------------------------------------------------------------ employees, tasks ---

@action("getMonthlyAttendance")
def get_monthly_attendance(lreq, *_):
    return json(m_attendance.get_monthly_attendance(inp(lreq, "month"), inp(lreq, "year"),
                                                    inp(lreq, "aspirant_registration_id")))


@action("getMonthlyAttendance", "ManagerController")
def get_monthly_attendance_manager(lreq, *_):
    return json(m_attendance.get_monthly_attendance(inp(lreq, "month"), inp(lreq, "year"), inp(lreq, "employee_id")))


@action("getEmployeeList")
def get_employee_list(lreq, *_):
    return m_attendance.get_employee_list(inp(lreq, "search"), inp(lreq, "controller"))


@action("getMonthlyAttendanceReport", "AdminController", "ManagerController")
def get_monthly_attendance_report(lreq, *_):
    moment = now()
    return json(m_attendance.get_monthly_attendance_report(lreq.input("month", moment.strftime("%m")),
                                                           lreq.input("year", moment.strftime("%Y"))))


TASK_EMPLOYEES = {"employee_id": "required|array|min:1",
                  "employee_id.*": "required|exists:aspirant_registration,aspirant_registration_id"}


def _task_failed(v):
    return json({"status": "error", "message": "Validation failed", "errors": v.messages()})


def _unique(values):
    out = []
    for v in values:
        if not any(loose_eq(v, o) for o in out):
            out.append(v)
    return out


def _update_task_status(lreq, no_tasks_message):
    modal = inp(lreq, "taskModalId")
    if modal in ("employeeRegularTask", "employeeBulkRegularTask"):
        v = validate(lreq.all(), {**TASK_EMPLOYEES, "date": ["required", "date", "date_format:Y-m-d"],
                                  "controller": "required|string|in:admin,manager",
                                  "task_status": "required|integer|in:0,1", "remarks": "nullable|string|max:255"})
        if v.fails():
            return _task_failed(v)
        day = inp(lreq, "date")
        if m_attendance.parse_dt(day) > m_attendance.today():
            return json({"status": "error", "message": "You cannot update routine task status for a future date."})
        existing = qb.table("routine_task_status").whereIn("employee_id", inp(lreq, "employee_id")) \
            .whereDate("date", day).first()
        if existing:
            updated = existing["updated_at"]
            moment = now().replace(tzinfo=None)
            last = m_attendance.parse_dt(updated) if updated is not None else moment
            if not (moment - last).total_seconds() < 24 * 3600:
                return json({"status": "error",
                             "message": "You can only update the routine task status within 24 hours of the last update."})
        employees = qb.table("aspirant_registration").whereIn("aspirant_registration_id", inp(lreq, "employee_id")) \
            .select("aspirant_registration_id", "designation_id").get()
        if not employees:
            return json({"status": "error", "message": "No valid employees found"})
        tasks = qb.table("employee_routine_task").whereIn("designation_id", _unique(e["designation_id"] for e in employees)) \
            .where("active", 1).select("employee_routine_task_id", "designation_id").get()
        if not tasks:
            return json({"status": "error", "message": no_tasks_message})
        for employee in employees:
            for task in tasks:
                if loose_eq(task["designation_id"], employee["designation_id"]):
                    qb.table("routine_task_status").updateOrInsert(
                        {"employee_id": employee["aspirant_registration_id"],
                         "employee_routine_task_id": task["employee_routine_task_id"], "date": day},
                        {"routine_task_status": inp(lreq, "task_status"), "remarks": inp(lreq, "remarks"),
                         "updated_at": now_text()})
        return json({"status": "success", "message": "Routine task statuses updated successfully for selected employees."})
    if modal == "employeeSpecialTask":
        v = validate(lreq.all(), {**TASK_EMPLOYEES, "task_status": "required|integer|in:0,1",
                                  "remarks": "nullable|string|max:255", "employee_special_task_id": "required|array|min:1",
                                  "employee_special_task_id.*":
                                      "required|integer|exists:employee_special_task,employee_special_task_id",
                                  "date": ["required", "date", "date_format:Y-m-d"]})
        if v.fails():
            return _task_failed(v)
        qb.table("employee_special_task").whereIn("employee_id", inp(lreq, "employee_id")) \
            .whereIn("employee_special_task_id", inp(lreq, "employee_special_task_id")) \
            .whereDate("due_on_date", inp(lreq, "date")) \
            .update({"status": inp(lreq, "task_status"), "remarks": inp(lreq, "remarks"), "updated": now_text()})
        return json({"status": "success", "message": "Special task status updated successfully."})
    return json({"status": "error", "message": "Invalid task modal ID"})


@action("updateTaskStatus", "AdminController")
def update_task_status_admin(lreq, *_):
    return _update_task_status(lreq, "No active routine tasks found for selected employees")


@action("updateTaskStatus", "ManagerController")
def update_task_status_manager(lreq, *_):
    return _update_task_status(lreq, "No active routine task found for selected employees")


def _assign_special_task(lreq, message):
    v = validate(lreq.all(), {"employee_id": "required|array", "employee_id.*": TASK_EMPLOYEES["employee_id.*"],
                              "special_task_statement": "required|string|max:255",
                              "start_date": "required|date|after_or_equal:today",
                              "end_date": "required|date|after_or_equal:start_date", "instruction": "nullable|string",
                              "controller": "required|string|in:admin,manager"})
    if v.fails():
        return _task_failed(v)
    from datetime import timedelta
    start, end = m_attendance.parse_dt(inp(lreq, "start_date")), m_attendance.parse_dt(inp(lreq, "end_date"))
    days = int(abs((end - start).total_seconds()) // 86400) + 1
    rows = []
    for emp in each(inp(lreq, "employee_id")):
        for i in range(days):
            rows.append({"employee_id": emp, "special_task_statement": inp(lreq, "special_task_statement"),
                         "due_on_date": (start + timedelta(days=i)).strftime("%Y-%m-%d"),
                         "instruction": inp(lreq, "instruction"), "status": 0, "created": now_text(), "updated": now_text()})
    qb.table("employee_special_task").insert(rows)
    return json({"status": "success", "message": message})


@action("assignSpecialTask", "AdminController")
def assign_special_task_admin(lreq, *_):
    return _assign_special_task(lreq, "Special tasks assigned successfully for the given employees and date range.")


@action("assignSpecialTask", "ManagerController")
def assign_special_task_manager(lreq, *_):
    return _assign_special_task(lreq, "Special task assigned successfully for the given employees and date range.")


@action("routineTaskBtnStatus", "ManagerController", "AspirantController")
def routine_task_btn_status(lreq, *_):
    v = validate(lreq.all(), {**TASK_EMPLOYEES, "date": ["required", "date", "date_format:Y-m-d"],
                              "controller": "required|string|in:admin,manager"})
    if v.fails():
        return json({"status": "error", "message": "Not allowed to Approve", "routine_task_btn": 0, "special_task_btn": None})
    day, today = m_attendance.parse_dt(inp(lreq, "date")), m_attendance.today()
    routine, routine_msg = 1, "You can approve this routine task"
    if day > today:
        routine, routine_msg = 0, "Routine task cannot be approved for a future date"
    add, add_msg = 1, "You can add a special task"
    if day < today:
        add, add_msg = 0, "Special task cannot be added for a past date"
    approve, approve_msg = 0, "No task available for approval"
    existing = qb.table("employee_special_task").whereDate("due_on_date", day) \
        .whereIn("employee_id", inp(lreq, "employee_id")).orderByDesc("updated").first()
    if day > today:
        approve, approve_msg = 0, "Special task cannot be approved for a future date"
    elif existing:
        if loose_eq(existing["status"], 1):
            hours = m_attendance.hours_between(m_attendance.parse_dt(existing["updated"]), now().replace(tzinfo=None))
            if hours > 24:
                approve, approve_msg = 0, "Already approved and cannot reapprove after 24 hours"
            else:
                approve, approve_msg = 1, "Already approved; reapprove within 24 hours allowed"
        else:
            approve, approve_msg = 1, "Task not yet approved; ready for approval"
    return json({"status": "success", "message": "Status fetched", "routine_task_btn": routine,
                 "routine_task_btn_message": routine_msg, "special_task_add_btn": add, "special_task_approve_btn": approve,
                 "special_task_add_btn_message": add_msg, "special_task_approve_btn_message": approve_msg})


@action("getLeaveType", "ManagerController", "AspirantController")
def get_leave_type(lreq, *_):
    options = PhpArray({"": "Select Leave Type"})
    for v in qb.table("leave_type as LT").get():
        options[v["leave_type_id"]] = v["leave_type_name"]
    partial = PhpArray({"": "Select Partial Day Leave Type", "0": "Full Day", "1": "First Half", "2": "Second Half",
                        "3": "Short Leave"})
    return json({"leave_types": options, "partial_day_types": partial})


@action("leave_apply", "ManagerController", "AspirantController")
def leave_apply(lreq, *_):
    v = validate(lreq.all(), {"date": "required|date", "partial_day_leave_type": "required|in:0,1,2,3",
                              "leave_type_id": "required"})
    if v.fails():
        return json({"message": "Validation Failed", "errors": v.messages()})
    qb.table("leave").insert({"employee_id": auth_attr("aspirant_registration_id"), "date": inp(lreq, "date"),
                              "partial_day_leave_type": inp(lreq, "partial_day_leave_type"),
                              "leave_type_id": inp(lreq, "leave_type_id")})
    return json({"status": "success", "message": "Leave Applied Successfully"}, 200)


@action("getGuests", "ManagerController", "AspirantController")
def get_guests(lreq, *_):
    value = to_str(lreq.input("value", ""))
    options = PhpArray({" ": "Select Guest"})
    for guest in qb.table("guest as G").where("contact_no", "LIKE", f"%{value}%").get():
        name = guest["name"] if guest["name"] is not None else "Unknown"
        options[to_str(guest["guest_id"])] = f"{to_str(name)} ({to_str(guest['contact_no'])})"
    return json({"option": options})


@action("getGuests", "ExecutiveController")
def get_guests_executive(lreq, *_):
    value = lreq.input("value", "")
    q = qb.table("guest as G").orderBy("G.guest_id", "desc")
    if not empty(value):
        q.where("G.contact_no", "like", f"%{to_str(value)}%").limit(20)
    else:
        q.limit(5)
    options = PhpArray({"": "Select Guest"})
    for guest in q.get():
        options[guest["guest_id"]] = to_str(guest["name"]) + " (" + to_str(guest["contact_no"]) + ")"
    return json({"option": options})


# --------------------------------------------------------------------------------- online orders ---

def _mark_read(rows, lreq):
    for d in rows:
        seen = qb.table("order_status").where("order_id", d["order_id"]).where("controller", inp(lreq, "controller")) \
            .where("user_id", inp(lreq, "user_id")).first()
        d["read"] = "1" if not empty(seen) else "0"
    return json({"success": "Data fetched", "data": rows})


@action("newOrders")
def new_orders(lreq, *_):
    rows = qb.table("orders as O").join("order_items as OI", "OI.order_id", "=", "O.order_id") \
        .join("bills as B", "O.order_id", "=", "B.order_id").join("customers as AR", "AR.customer_id", "=", "O.uid") \
        .groupBy("O.order_id").orderBy("O.order_id", "desc").get()
    return _mark_read(rows, lreq)


@action("newOrders", "CoordinatorController")
def new_orders_coordinator(lreq, *_):
    rows = qb.table("orders as O").join("order_items as OI", "OI.order_id", "=", "O.order_id").groupBy("O.order_id") \
        .where("O.vendor_id", auth_attr("company_detail_id")).orderBy("O.order_id", "desc").get()
    return _mark_read(rows, lreq)


@action("update_order_status")
def update_order_status(lreq, *_):
    order_id, controller, user_id = inp(lreq, "order_id"), inp(lreq, "controller"), inp(lreq, "user_id")
    seen = qb.table("order_status").where("order_id", order_id).where("controller", controller) \
        .where("user_id", user_id).first()
    if empty(seen):
        qb.table("order_status").insert({"order_id": order_id, "controller": controller, "user_id": user_id,
                                         "read": inp(lreq, "update_order_status")})
    else:
        qb.table("order_status").where("order_id", order_id).where("controller", controller).delete()
    return json({"success": "Data fetched"})


def update_order(order_id, status, driver_id):
    """Crud_model::update_order()"""
    order = qb.table("orders").where("order_id", order_id).first()
    states = json_decode(prop(order, "status"), True)
    notes = array_push_target(json_decode(order["notes"]))
    notes.append({"status": "1", "value": "Order " + to_str(status), "time": php_date("M d, Y g:i A", now())})
    if isset(states, 0, "id") and loose_eq(states[0]["id"], "1"):
        states[0]["status"] = status
    values = {"status": phpjson.dumps(states), "driver_id": driver_id}
    if loose_eq(status, "prepared"):
        values["isReady"] = 1
    values["notes"] = phpjson.dumps(notes)
    qb.table("orders").where("order_id", order_id).update(values)
    # the controller wraps this JsonResponse in response()->json() again
    return json({"headers": phpjson.PhpObject(), "original": {"success": "updated successfully"}, "exception": None})


@action("updateOrder")
def update_order_action(lreq, *_):
    return update_order(inp(lreq, "order_id"), inp(lreq, "status"), inp(lreq, "driver_id"))


DRIVER_STATUS = {"created": "Created", "accepted": "Accepted", "preparing": "Preparing", "prepared": "Prepared",
                 "pickedup": "Picked Up", "outfordelivery": "Out For Delivery", "delivered": "Delivered",
                 "cancelled": "Cancelled"}


def drivers_with_distance(status: dict) -> dict:
    rows = qb.table("drivers").whereNotNull("lat").where("lat", "!=", "").whereNotNull("lng").where("lng", "!=", "").get()
    lat_from, lon_from = deg2rad(30.248124), deg2rad(77.050077)
    for d in rows:
        lat_to, lon_to = deg2rad(d["lat"]), deg2rad(d["lng"])
        angle = 2 * math.asin(math.sqrt(math.pow(math.sin((lat_to - lat_from) / 2), 2) + math.cos(lat_from)
                                        * math.cos(lat_to) * math.pow(math.sin((lon_to - lon_from) / 2), 2)))
        d["distance"] = 6371 * angle
    return {"drivers": rows, "status": status}


@action("drivers")
def drivers(lreq, *_):
    return json(drivers_with_distance(dict(DRIVER_STATUS)))


@action("drivers", "kitchenController")
def drivers_kitchen(lreq, *_):
    return json(drivers_with_distance({"preparing": "Preparing", "prepared": "Prepared"}))


@action("status", "CounterManagerController", "CoordinatorController")
def status_list(lreq, *_):
    return json({k: v for k, v in DRIVER_STATUS.items() if k not in ("created", "preparing")})


# ------------------------------------------------------------------------------- one controller ---

@action("update_profile_status", "AdminController")
def update_profile_status(lreq, *_):
    user = qb.table("aspirant_registration").where("aspirant_registration_id", inp(lreq, "user_id")).first()
    if user:
        qb.table("company_detail").where("company_detail_id", user["company_detail_id"]).update({"status": inp(lreq, "status")})
    return None


@action("get_profile_status", "AdminController")
def get_profile_status(lreq, *_):
    user = qb.table("aspirant_registration").where("aspirant_registration_id", inp(lreq, "user_id")).first()
    if user:
        company = qb.table("company_detail").where("company_detail_id", user["company_detail_id"]).first()
        return json({"status": prop(company, "status")})
    return None


@action("getLastInsertedId", "AttendancePullApiController")
def last_punch_id(lreq, *_):
    row = qb.table("attendances1").where("machine_no", 101).orderBy("id", "desc").first()
    return row["punch_id"] if row else 0


@action("pullData", "AttendancePullApiController")
def pull_data(lreq, *_):
    records = coalesce(lreq.all(), "res")
    if not isinstance(records, (list, dict)):
        return json({"message": "Invalid data format"}, 400)
    count = 0
    for record in each(records):
        qb.table("attendances1").insert({k: coalesce(record, k) for k in
                                         ("employee_id", "punch_time", "machine_no", "punch_id", "data_push_time")})
        count += 1
    return json({"message": "Filtered attendance records saved successfully!", "inserted_count": count,
                 "received_count": len(records)})


@action("menu_category", "MobileAPIController")
def mobile_menu_category(lreq, *_):
    return json(PhpArray({"1": "test"}))


def request():
    return current_request()
