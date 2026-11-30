"""Requests of the staff APIs for legacy_compare.py: (name, method, path, {data, form, files, capture}, token key).

delete_data is left out on purpose: it removes rows."""
from __future__ import annotations

ROLES = ["admin", "manager", "counter_manager", "store_manager", "coordinator", "executive", "kitchen", "waiter", "employee"]
HAS = {  # actions not every role has a route for
    "get_button_info": set(ROLES) - {"employee"},
    "get_side_bar1": set(ROLES) - {"waiter"},
    "page_action_button": set(ROLES) - {"employee", "waiter", "kitchen"},
    "user-profile": set(ROLES) - {"waiter", "kitchen"},
    "report_pdf": set(ROLES) - {"employee", "waiter", "kitchen"},
    "get_admission_form": set(ROLES) - {"waiter", "kitchen"},
}
PAGES = ["vendor_detail", "delivery_charges", "uploadpdf", "summary", "users", "fdusers", "room_bookings", "rooms",
         "rooms_feature", "orders", "discount", "notifications", "reports", "broadcast", "procurement_detail",
         "ingredient_purchase", "issuing_detail", "issuing_detail_all", "consumption_detail", "consumption_formula",
         "consumption_detail_all", "menu_category", "menu", "guest", "delivered_orders", "guest_event_detail",
         "executive_visit_detail", "room_occupancy", "guest_comment_card", "privilege_card_detail", "privilege_card",
         "serving_table", "ingredient_category", "ingredient", "bill_detail", "bill_detail_all", "counter_manager",
         "executive", "driver", "total_sale", "daily_sale", "daily_sale_consolidated", "daily_sale_all",
         "daily_sale_consolidated_all", "kitchen_order_ticket", "component", "customer_detail", "no_such_page"]
FORM_PAGES = ["menu", "menu_category", "guest", "vendor_detail", "ingredient", "ingredient_category", "serving_table",
              "driver", "counter_manager", "privilege_card", "privilege_card_detail", "room_occupancy", "guest_comment_card",
              "guest_event_detail", "executive_visit_detail", "delivery_charges", "discount", "notifications", "broadcast",
              "uploadpdf", "procurement_detail", "component", "customer", "employee_leave_allotment", "bill_detail", "orders",
              "menu_revision", "no_such_page"]
SORT_PAGES = ["bill_detail", "delivered_orders", "guest", "menu", "orders", "users", "Vendor", "product", "none"]
OPTIONS = ["admission_current_session", "select_restaurant", "revision", "admission_current_sem", "status_order",
           "payment_status1", "showhide", "template_id", "veg", "customer_id", "vendor_id", "guest_type_id_option",
           "employee_id", "guest_id", "privilege_card_id", "leave_type_id", "option_table", "programme_type",
           "programme_id_list", "specialization_id", "set_as_default", "country", "source_type_id", "guest_type_id",
           "year_list_option", "month_list_option", "month", "state", "city", "gender", "active", "status",
           "status_booking", "procurement_status", "room", "star", "qualification", "menu_category_id", "item_id",
           "ingredient_category_id", "billing_counter", "payment_mode_id", "service_mode_id", "payment_mode", "event_list",
           "event_type_id", "adv_source_name_id", "premises_id", "specialization_id_list", "selected_event_id",
           "event_participant_list", "nothing"]


def _login_cases():
    for role in ROLES:
        yield f"login {role}", "POST", "api/auth/login", {"data": {"email": f"gold_{role}@x.com", "password": "gold1234"},
                                                          "capture": role}, None
    yield "login wrong password", "POST", "api/auth/login", {"data": {"email": "gold_admin@x.com", "password": "nope1"}}, None
    yield "login unknown", "POST", "api/auth/login", {"data": {"email": "nobody@x.com", "password": "nope1"}}, None
    yield "login invalid", "POST", "api/auth/login", {"data": {"email": "x", "password": "1"}}, None
    yield "login empty", "POST", "api/auth/login/zz", {"data": {}}, None


def _auth_cases():
    for role, controller in (("admin", "admin"), ("admin", "waiter"), ("employee", "employee"), ("kitchen", "zz")):
        yield f"auth profile {role} {controller}", "POST", "api/auth/user-profile", {"data": {"controller": controller}}, role
    yield "auth profile none", "POST", "api/auth/user-profile", {"data": {}}, None
    yield "employee profile", "GET", "api/employee/user-profile?controller=employee", {}, "employee"
    for field in ("user_type", "name", "password", "email_verified_at", "nothing", ""):
        yield f"user_status {field}", "POST", "api/auth/user_status", {"data": {"field": field}}, "admin"
        yield f"user_dashboard {field}", "POST", "api/auth/user_dashboard", {"data": {"field": field}}, "manager"
    for role in ROLES:
        yield f"dashboard of {role}", "POST", "api/auth/user_dashboard", {"data": {"field": "user_type"}}, role
    yield "user_dashboard no token", "POST", "api/auth/user_dashboard", {"data": {"field": "user_type"}}, None
    yield "user_status no token", "POST", "api/auth/user_status", {"data": {"field": "user_type"}}, None
    yield "auth options no token", "POST", "api/auth/get_form_option", {"data": {"id": "gender"}}, None
    yield "auth options vendor no token", "POST", "api/auth/get_form_option", {"data": {"id": "vendor_id"}}, None
    yield "register_form menu", "POST", "api/auth/register_form", {"data": {"page": "guest"}}, None
    yield "register_form none", "POST", "api/auth/register_form", {"data": {}}, None
    yield "register", "POST", "api/auth/register", {"data": {"email": "a@b.com"}}, None
    yield "forgot2 otp", "POST", "api/auth/forgot_password2/generate-otp", {"data": {"email": "a@b.com"}}, None
    yield "forgot2 menu", "POST", "api/auth/forgot_password2/discount", {"data": {"email": "a@b.com"}}, None
    yield "forgot2 none", "POST", "api/auth/forgot_password2", {"data": {}}, None
    yield "forgot invalid", "POST", "api/auth/forgot_password", {"data": {"param": "generate_otp", "contact_no": "12"}}, None
    yield "forgot unknown", "POST", "api/auth/forgot_password", {"data": {"param": "generate_otp", "contact_no": "1111111111"}}, None
    yield "forgot reset invalid", "POST", "api/auth/forgot_password", {"data": {"contact_no": "1111111111"}}, None
    yield "forgot reset unknown", "POST", "api/auth/forgot_password", {"data": {
        "contact_no": "1111111111", "otp": "1", "password": "abcdef", "password_confirmation": "abcdef"}}, None
    yield "reset invalid", "POST", "api/auth/reset_password", {"data": {"contact_no": "x", "otp": "y", "password": "1"}}, None
    yield "reset mismatch", "POST", "api/auth/reset_password", {"data": {
        "contact_no": "1111111111", "otp": "1", "password": "abcdef", "password_confirmation": "abcdeg"}}, None
    yield "reset unknown", "POST", "api/auth/reset_password", {"data": {
        "contact_no": "1111111111", "otp": "1", "password": "abcdef", "password_confirmation": "abcdef"}}, None
    yield "reset wrong otp", "POST", "api/auth/reset_password", {"data": {
        "contact_no": "9876543210", "otp": "987654", "password": "abcdef", "password_confirmation": "abcdef"}}, None
    yield "request_otp unknown", "POST", "api/auth/request_otp", {"data": {"email": "none@x.com"}}, "admin"
    yield "request_otp", "POST", "api/auth/request_otp", {"data": {"email": "gold_waiter@x.com"}}, "admin"
    yield "verify_otp", "POST", "api/auth/verify_otp", {"data": {"email": "gold_waiter@x.com", "enterOtp": "1"}}, "admin"
    yield "executive drivers", "GET", "api/executive/drivers", {}, "executive"
    yield "executive drivers no token", "GET", "api/executive/drivers", {}, None


def _generic_cases():
    for role in ROLES:
        def has(a):
            return role in HAS.get(a, ROLES)
        base = f"api/{role}/"
        yield f"{role} no token", "POST", base + "get_page_env", {"data": {"page": "menu", "controller": role}}, None
        yield f"{role} no token html", "POST", base + "get_page_env", {"data": {}, "headers": {"Accept": "*/*"}}, None
        other = "waiter" if role != "waiter" else "admin"
        yield f"{role} other role", "POST", base + "get_page_env", {"data": {"page": "menu", "controller": role}}, other
        for page in ("dashboard", "menu", "zz"):
            for ctrl in (role, "admin"):
                yield f"{role} env {page} {ctrl}", "POST", base + "get_page_env", {"data": {"page": page, "controller": ctrl}}, role
                yield f"{role} info {page} {ctrl}", "POST", base + "get_page_info", {"data": {"page": page, "controller": ctrl}}, role
                yield f"{role} dashboard {page} {ctrl}", "POST", base + "get_dashboard_data", {"data": {"page": page, "controller": ctrl}}, role
        yield f"{role} env exec menu", "POST", base + "get_page_env", {"data": {"page": "menu", "controller": "executive"}}, role
        yield f"{role} sidebar", "POST", base + "get_side_bar", {"data": {"page": "dashboard", "controller": role}}, role
        yield f"{role} sidebar none", "POST", base + "get_side_bar", {"data": {}}, role
        if has("get_side_bar1"):
            yield f"{role} sidebar1", "POST", base + "get_side_bar1", {"data": {"page": "dashboard", "controller": role}}, role
            yield f"{role} sidebar1 quote", "POST", base + "get_side_bar1", {"data": {"controller": "a'b"}}, role
        if has("get_button_info"):
            for page in ("menu", "zz"):
                yield f"{role} button {page}", "POST", base + "get_button_info", {"data": {"page": page}}, role
        if has("user-profile"):
            yield f"{role} profile", "GET", base + "user-profile", {}, role
        if has("get_admission_form"):
            yield f"{role} admission", "POST", base + "get_admission_form", {"data": {"page": "x"}}, role
        if has("report_pdf"):
            yield f"{role} report", "POST", base + "report_pdf", {"data": {"production_note_id": 1}}, role
        if has("page_action_button"):
            for page in ("issuing_detail_all", "order", "production_note", "requisition_note", "purchase_order", "zz"):
                for act in ("edit_1", "edit_999999", "edit"):
                    yield f"{role} action {page} {act}", "POST", base + "page_action_button", {"data": {"page": page, "action_id": act}}, role
                yield f"{role} confirm {page}", "POST", base + "page_action_button_confirm", {"data": {"page": page, "action_id": "a_999999"}}, role
        yield f"{role} form menu", "POST", base + "get_form_field", {"data": {"page": "menu", "v1": "a", "v2": "add"}}, role
        yield f"{role} form none", "POST", base + "get_form_field/zz", {"data": {}}, role
        yield f"{role} search none", "GET", base + "get_search_bar_data", {}, role
        yield f"{role} search orders", "GET", base + "get_search_bar_data/orders", {}, role
        yield f"{role} option none", "POST", base + "get_option", {"data": {"id": "gender"}}, role
        yield f"{role} option empty", "POST", base + "get_option", {"data": {"id": "gender", "sortData": []}}, role
        yield f"{role} option", "POST", base + "get_option", {"data": {"id": "gender", "page": "x", "sortData": [{"id": "a", "value": "1"}]}}, role
        yield f"{role} option bad", "POST", base + "get_option", {"data": {"id": "gender", "sortData": [{"x": 1}]}}, role
        yield f"{role} option table", "POST", base + "get_option", {"data": {"id": "TABLE", "sortData": [{"id": "a", "value": "1"}]}}, role
        yield f"{role} form option", "POST", base + "get_form_option", {"data": {"id": "menu_category_id"}}, role
        for page in ("menu", "orders", "bill_detail", "guest", "kitchen_order_ticket", "no_such_page"):
            yield f"{role} table {page}", "POST", base + "get_table_data_a", {"data": {"page": page}}, role
        yield f"{role} table search", "POST", base + "get_table_data_a", {"data": {"page": "menu", "search": "pan", "event": {"pageIndex": 2, "pageSize": 5}}}, role
        yield f"{role} attendance", "POST", base + "attendance", {"data": {}}, role
        yield f"{role} attendance old", "POST", base + "attendance", {"data": {"month": "6", "year": "2025", "aspirant_registration_id": 41, "employee_id": 41}}, role
        for ctrl in ("admin", "manager", "x"):
            yield f"{role} employees {ctrl}", "POST", base + "employee_list", {"data": {"controller": ctrl}}, role
        yield f"{role} employees search", "POST", base + "employee_list", {"data": {"controller": "manager", "search": "ma"}}, role


def _admin_cases():
    base = "api/admin/"
    for page in PAGES:
        yield f"page {page}", "POST", base + "get_table_data_a", {"data": {"page": page, "event": {"pageIndex": 1, "pageSize": 10}}}, "admin"
        yield f"page {page} search", "POST", base + "get_table_data_a", {"data": {"page": page, "search": "a", "event": {"pageIndex": 1, "pageSize": 3}}}, "admin"
        yield f"page {page} p2", "POST", base + "get_table_data_a", {"data": {"page": page, "event": {"pageIndex": 2, "pageSize": "4", "sortTableId": "x", "sortButtonStatus": 1}}}, "admin"
    sort = [{"id": "month", "value": "6"}, {"id": "payment_status1", "value": "1"}, {"id": "status_order", "value": "delivered"}]
    dates = [{"id": "start_date", "value": "2025-01-01"}, {"id": "end_date", "value": "2025-12-31"}, {"id": "status_order", "value": "0"}]
    for page in ("orders", "delivered_orders", "reports"):
        yield f"page {page} sorted", "POST", base + "get_table_data_a", {"data": {"page": page, "sortData": sort, "event": {"pageIndex": 1, "pageSize": 5}}}, "admin"
        yield f"page {page} dates", "POST", base + "get_table_data_a", {"data": {"page": page, "sortData": dates, "event": {"pageIndex": 1, "pageSize": 5}}}, "admin"
    yield "page guest city", "POST", base + "get_table_data_a", {"data": {"page": "guest", "sortData": [{"id": "guest_type_id_option", "value": "2"}, {"id": "city_id_option", "value": "Ambala"}]}}, "admin"
    yield "page bill counter", "POST", base + "get_table_data_a", {"data": {"page": "bill_detail_all", "sortData": [{"id": "billing_counter", "value": "4"}]}}, "admin"
    yield "page users kp", "POST", base + "get_table_data_a", {"data": {"page": "users", "sortData": [{"id": "select_restaurant", "value": "kailash-parvatam"}]}}, "admin"
    yield "page zero size", "POST", base + "get_table_data_a", {"data": {"page": "menu", "event": {"pageIndex": 1, "pageSize": 0}}}, "admin"
    yield "page text size", "POST", base + "get_table_data_a", {"data": {"page": "menu", "event": {"pageIndex": 1, "pageSize": "x"}}}, "admin"
    yield "page bad event", "POST", base + "get_table_data_a", {"data": {"page": "menu", "event": {"pageIndex": 1}}}, "admin"
    yield "page text event", "POST", base + "get_table_data_a", {"data": {"page": "menu", "event": "x"}}, "admin"
    for role, page in (("coordinator", "order_detail1"), ("admin", "order_detail"), ("counter_manager", "bill_detail"),
                       ("counter_manager", "daily_sale"), ("counter_manager", "total_sale"), ("counter_manager", "daily_sale_consolidated"),
                       ("store_manager", "procurement_detail"), ("store_manager", "ingredient"), ("counter_manager", "issuing_detail"),
                       ("counter_manager", "consumption_detail"), ("employee", "guest"), ("waiter", "serving_table")):
        yield f"{role} page {page}", "POST", f"api/{role}/get_table_data_a", {"data": {"page": page, "event": {"pageIndex": 1, "pageSize": 5}}}, role
    for page in FORM_PAGES:
        for v2 in ("add", "edit_1", "edit_2_1", "edit_999999", "edit", "add_1_2"):
            yield f"form {page} {v2}", "POST", base + "get_form_field", {"data": {"page": page, "v2": v2}}, "admin"
    for page in SORT_PAGES:
        yield f"search bar {page}", "GET", base + "get_search_bar_data/" + page, {}, "admin"
    for option in OPTIONS:
        yield f"dropdown {option}", "POST", base + "get_form_option", {"data": {"id": option}}, "admin"
        yield f"dropdown {option} value", "POST", base + "get_form_option", {"data": {"id": option, "VL": "India", "ID": "country"}}, "admin"
    yield "dropdown city", "POST", base + "get_form_option", {"data": {"id": "city", "VL": "Haryana", "ID": "state"}}, "admin"
    yield "dropdown programme", "POST", base + "get_form_option", {"data": {"id": "programme_id_list", "VL": "x", "ID": "programme_type"}}, "admin"
    yield "report month", "POST", base + "get_monthly_attendance_report", {"data": {"month": "6", "year": "2025"}}, "admin"
    yield "report now", "POST", base + "get_monthly_attendance_report", {"data": {}}, "admin"
    yield "report future", "POST", base + "get_monthly_attendance_report", {"data": {"month": "1", "year": "2030"}}, "admin"
    yield "manager report", "POST", "api/manager/get_monthly_attendance_report", {"data": {"month": 5, "year": 2025}}, "manager"
    yield "profile status", "POST", base + "get_profile_status", {"data": {"user_id": 3}}, "admin"
    yield "profile status none", "POST", base + "get_profile_status", {"data": {"user_id": 0}}, "admin"
    yield "profile status set", "POST", base + "update_profile_status", {"data": {"user_id": 3, "status": 1}}, "admin"
    yield "drivers", "GET", base + "drivers", {}, "admin"
    yield "kitchen drivers", "GET", "api/kitchen/drivers", {}, "kitchen"
    yield "counter status", "GET", "api/counter_manager/status", {}, "counter_manager"
    yield "order read", "POST", base + "update_order_status", {"data": {"order_id": 5, "controller": "admin", "user_id": 3, "update_order_status": 1}}, "admin"
    yield "new orders coordinator", "POST", "api/coordinator/newOrders", {"data": {"controller": "coordinator", "user_id": 96}}, "coordinator"
    yield "update order none", "POST", base + "update_order", {"data": {"order_id": 0, "status": "x"}}, "admin"
    yield "leave types", "GET", "api/manager/get_leave_type", {}, "manager"
    yield "leave types emp", "GET", "api/employee/get_leave_type", {}, "employee"
    yield "leave invalid", "POST", "api/employee/leave_apply", {"data": {"date": "x", "partial_day_leave_type": "9"}}, "employee"
    yield "leave ok", "POST", "api/employee/leave_apply", {"data": {"date": "2026-12-01", "partial_day_leave_type": "1", "leave_type_id": 1}}, "employee"
    yield "guests", "POST", "api/manager/select_search_option", {"data": {"value": "98"}}, "manager"
    yield "guests exec", "POST", "api/executive/select_search_option", {"data": {"value": "98"}}, "executive"
    yield "guests exec none", "POST", "api/executive/select_search_option", {"data": {}}, "executive"
    for role in ("manager", "employee"):
        for day in ("2026-11-01", "2030-01-01", "x"):
            yield f"btn {role} {day}", "POST", f"api/{role}/routine_task_btn_status", {"data": {"employee_id": [41], "date": day, "controller": "manager"}}, role
    for role in ("admin", "manager"):
        path = f"api/{role}/" + ("update_routine_task_status" if role == "admin" else "update_task_status")
        yield f"task invalid {role}", "POST", path, {"data": {"taskModalId": "employeeRegularTask", "employee_id": [0, 41]}}, role
        yield f"task modal {role}", "POST", path, {"data": {"taskModalId": "x"}}, role
        yield f"task future {role}", "POST", path, {"data": {"taskModalId": "employeeRegularTask", "employee_id": [41], "date": "2030-01-01", "controller": "admin", "task_status": 1}}, role
        yield f"task ok {role}", "POST", path, {"data": {"taskModalId": "employeeRegularTask", "employee_id": [41, 3], "date": "2025-06-03", "controller": "admin", "task_status": 1, "remarks": "good"}}, role
        yield f"task special invalid {role}", "POST", path, {"data": {"taskModalId": "employeeSpecialTask", "employee_id": [41]}}, role
        yield f"assign invalid {role}", "POST", f"api/{role}/assign_special_task", {"data": {"employee_id": [999999], "start_date": "2020-01-01"}}, role
        yield f"assign ok {role}", "POST", f"api/{role}/assign_special_task", {"data": {"employee_id": [41, 3], "special_task_statement": "t", "start_date": "2027-01-30", "end_date": "2027-02-02", "controller": role}}, role
    yield "last punch", "GET", "api/get_lastid_attendances", {}, None
    yield "pull invalid", "POST", "api/pull_Data", {"data": {}}, None
    yield "pull ok", "POST", "api/pull_Data", {"data": {"res": [{"employee_id": 41, "punch_time": "2026-11-01 09:00:00", "machine_no": 101, "punch_id": 5}, {"x": 1}]}}, None
    yield "mobile menu", "POST", "api/mb_api/menu_category", {"data": {}}, None


def _store_cases():
    base = "api/admin/store_data/"
    for page in FORM_PAGES:
        yield f"store {page} empty", "POST", base + f"{page}/add", {"data": {}}, "admin"
        yield f"store {page} empty exec", "POST", f"api/executive/store_data/{page}/add", {"data": {}}, "executive"
    yield "store nothing", "POST", "api/admin/store_data", {"data": {}}, "admin"
    yield "store category", "POST", base + "menu_category/add", {"data": {"menu_category_name": "Gold", "active": "1", "order": "3", "revision": "1", "menu_revision_id": "1"}}, "admin"
    yield "store category edit", "POST", base + "menu_category/edit_1", {"data": {"menu_category_name": "Gold2", "active": "1", "order": "3", "menu_revision_id": "1"}}, "admin"
    yield "store menu", "POST", base + "menu/add", {"data": {"item_name": "Gold item", "menu_category_id": 1, "rate": "10.5", "item_gst": "5", "item_description": "d", "veg": "1", "active": "1"}}, "admin"
    yield "store discount", "POST", base + "discount/add", {"data": {"code": "G1", "discount": "5", "amount": "10", "min_order": "1", "status": "1", "title": "x", "description": "y", "percentage": "4", "min_price": "2", "max_price": "3"}}, "admin"
    yield "store charges", "POST", base + "delivery_charges/add", {"data": {"km": "5", "charges": "20", "min_price": "1", "distance": "2", "price": "3", "amount": "1"}}, "admin"
    yield "store serving", "POST", base + "serving_table/add", {"data": {"serving_table_name": "G1", "active": "1"}}, "admin"
    yield "store serving edit", "POST", base + "serving_table/edit_1", {"data": {"serving_table_name": "G2", "active": "1"}}, "admin"
    yield "store ingredient category", "POST", base + "ingredient_category/add", {"data": {"ingredient_category_name": "Gold"}}, "admin"
    yield "store vendor", "POST", base + "vendor_detail/add", {"data": {"vendor_name": "Gold", "vendor_mobile": "9", "vendor_email": "a@b.c", "vendor_country": "India", "vendor_state": "Haryana", "vendor_city": "Ambala", "vendor_address": "x", "vendor_gst_no": "1", "vendor_gstn": "1"}}, "admin"
    yield "store weird action", "POST", base + "serving_table/copy_1", {"data": {"serving_table_name": "G2", "active": "1"}}, "admin"
    yield "store extra", "POST", base + "serving_table/add", {"data": {"serving_table_name": "G3", "active": "1", "extra_field": "company_detail_id|2*zz"}}, "admin"


def _note_cases():
    pairs = [("create_procurement_note", "admin"), ("create_procurement_note", "store_manager"),
             ("create_procurement_note_search", "admin"), ("create_procurement_note_search", "store_manager"),
             ("create_issuing_note", "admin"), ("create_issuing_note", "counter_manager"),
             ("create_consumption_note", "admin"), ("create_consumption_note", "counter_manager"),
             ("create_consumption_formula", "admin"), ("create_bill", "admin"), ("create_bill", "counter_manager"),
             ("create_table_order", "counter_manager"), ("create_table_order", "waiter")]
    for action, role in pairs:
        for body in ({}, {"menu_category_id": 1, "ingredient_category_id": 1, "serving_table_id": 1}, {"serving_table_id": 0}):
            yield f"{role} {action} {sorted(body)}", "POST", f"api/{role}/{action}", {"data": body}, role
    for action, role, key in (("edit_procurement_note", "admin", "procurement_note_id"), ("edit_procurement_note", "store_manager", "procurement_note_id"),
                              ("edit_procurement_note_search", "admin", "procurement_note_id"), ("edit_procurement_note_search", "store_manager", "procurement_note_id"),
                              ("edit_issuing_note", "admin", "issuing_note_id"), ("edit_issuing_note", "counter_manager", "issuing_note_id"),
                              ("edit_consumption_note", "admin", "consumption_note_id"), ("edit_consumption_note", "counter_manager", "consumption_note_id"),
                              ("edit_consumption_formula", "admin", "item_id")):
        for value in ("edit_1", "edit_2", "edit_5", "edit_12", "edit_0", "edit_999999", "edit"):
            yield f"{role} {action} {value}", "POST", f"api/{role}/{action}", {"data": {key: value}}, role
    for role in ("admin", "store_manager"):
        yield f"{role} ingredient search", "POST", f"api/{role}/ingredient_search", {"data": {"ing_search": "at"}}, role
        yield f"{role} vendor status", "POST", f"api/{role}/vendor_status", {"data": {"vendor_id": 1}}, role
        yield f"{role} vendor status none", "POST", f"api/{role}/vendor_status", {"data": {"vendor_id": 0}}, role
    line = {"item_id": 1, "item_name": "Gold", "rate": "10", "item_gst": "5", "quantuty": 2, "total": "20", "item_description": "x"}
    for role in ("admin", "counter_manager"):
        for name, bill, detail in (("none", None, None), ("zero", {"total_quantity": 0}, []), ("no lines", {"total_quantity": 1}, None),
                                   ("zero line", {"total_quantity": 1, "bill_id": 1}, [{**line, "quantuty": 0}]),
                                   ("ok", {"bill_id": 1, "total_quantity": 2, "total": "20", "cgst": "1", "sgst": "1", "payment_mode_id": 1}, [line]),
                                   ("bad column", {"bill_id": 1, "total_quantity": 2, "nope": 1}, [line])):
            yield f"{role} update_bill {name}", "POST", f"api/{role}/update_bill", {"data": {"bill": bill, "bill_detail": detail}}, role
    for role in ("waiter", "counter_manager"):
        for name, order, detail in (("zero", {"total_quantity": 0}, []), ("zero line", {"total_quantity": 1, "table_order_id": 1}, [{**line, "quantuty": 0}]),
                                    ("ok", {"table_order_id": 1, "total_quantity": 2, "total": "20"}, [line])):
            yield f"{role} update_table_order {name}", "POST", f"api/{role}/update_table_order", {"data": {"table_order": order, "table_order_detail": detail}}, role
    yield "serving tables", "POST", "api/waiter/get_serving_table", {"data": {}}, "waiter"
    yield "close table", "POST", "api/waiter/close_table_order", {"data": {"serving_table_id": 1}}, "waiter"
    yield "table wise", "POST", "api/counter_manager/get_table_wise_billing", {"data": {}}, "counter_manager"
    for bill in (1, 0, 5):
        yield f"create table wise {bill}", "POST", "api/counter_manager/create_table_wise_billing", {"data": {"bill_id": bill}}, "counter_manager"
    yield "service charges", "POST", "api/counter_manager/get_service_charges", {"data": {"service_mode_id": 1}}, "counter_manager"
    yield "service charges none", "POST", "api/counter_manager/get_service_charges", {"data": {}}, "counter_manager"
    for order in (0, 5, 900):
        yield f"order details {order}", "POST", "api/counter_manager/order_details", {"data": {"order_id": order}}, "counter_manager"
    yield "kot", "POST", "api/kitchen/get_kot", {"data": {}}, "kitchen"
    yield "kot current", "POST", "api/kitchen/kitchen_order_ticket_current", {"data": {}}, "kitchen"
    for value in ("a_1", "a_999999", "a"):
        yield f"kitchen pdf {value}", "POST", "api/kitchen/download_pdf", {"data": {"page": "kitchen_order_ticket", "id": value}}, "kitchen"
    for kind, role in (("issuing", "admin"), ("consumption", "admin"), ("issuing", "counter_manager"), ("consumption", "counter_manager")):
        for name, note in (("zero", {"total_quantity": 0}), ("no date", {"total_quantity": 1}),
                           ("zero line", {"total_quantity": 1, f"{kind}_date": "2026-11-01", f"{kind}_note_id": 999999})):
            yield f"{role} update_{kind} {name}", "POST", f"api/{role}/update_{kind}_note", {"data": {
                f"{kind}_note": note, f"{kind}_note_detail": [{"ingredient_id": 1, "quantity": 0}]}}, role
        yield f"{role} update_{kind} unknown", "POST", f"api/{role}/update_{kind}_note", {"data": {
            f"{kind}_note": {"total_quantity": 1, f"{kind}_date": "2026-11-01", f"{kind}_note_id": 999999},
            f"{kind}_note_detail": []}}, role
    for role in ("admin", "store_manager"):
        for name, note in (("zero", {"total_quantity": 0}), ("no date", {"total_quantity": 1}),
                           ("no invoice", {"total_quantity": 1, "procurement_date": "2026-11-01"}),
                           ("no vendor", {"total_quantity": 1, "procurement_date": "2026-11-01", "invoice_no": "1"}),
                           ("empty vendor", {"total_quantity": 1, "procurement_date": "2026-11-01", "invoice_no": "1", "vendor_id": ""}),
                           ("unknown", {"total_quantity": 1, "procurement_date": "2026-11-01", "invoice_no": "1", "vendor_id": 1, "procurement_note_id": 999999})):
            yield f"{role} update_procurement {name}", "POST", f"api/{role}/update_procurement_note", {"data": {"procurement_note": note, "procurement_note_detail": []}}, role
    yield "formula zero", "POST", "api/admin/update_consumption_formula", {"data": {"consumption_formula": {"total_quantity": 0}}}, "admin"
    yield "module none", "POST", "api/employee/store_module_data", {"data": {}}, "employee"
    yield "module 1", "POST", "api/employee/store_module_data/x/1", {"data": {"a": 1}}, "employee"
    yield "module edit", "POST", "api/employee/store_module_data/x/edit", {"data": {}}, "employee"


def _manager_cases():
    base = "api/manager/"
    for path, method in (("get_partial_day_leave_type", "GET"), ("get_leave_status", "GET"), ("employee_pyramid", "POST"),
                         ("task_list", "POST"), ("get_task_statuses", "POST"), ("create_task_team", "POST"), ("get_task_team", "POST")):
        yield f"manager {path}", method, base + path, {"data": {}} if method == "POST" else {}, "manager"
    yield "manager task_list filter", "POST", base + "task_list?status=Pending&status_id=2", {"data": {}}, "manager"
    for task in (4, 17, 0, None):
        yield f"manager sub_task_list {task}", "POST", base + "sub_task_list", {"data": {"task_id": task}}, "manager"
        yield f"manager messages {task}", "POST", base + "get_task_messages_by_task_id", {"data": {"task_id": task}}, "manager"
        yield f"manager reports {task}", "POST", base + "get_task_reports", {"data": {"task_id": task}}, "manager"
        yield f"manager back task {task}", "POST", base + f"get_back_task/{task}", {"data": {}}, "manager"
    yield "manager back task", "POST", base + "get_back_task", {"data": {}}, "manager"
    for search in ("", "a", "zzzzz"):
        yield f"manager employee search {search}", "POST", base + "employee_select_search", {"data": {"search": search}}, "manager"
        yield f"manager task search {search}", "POST", base + "task_select_search", {"data": {"search": search}}, "manager"
    yield "manager leaves invalid", "POST", base + "leave/update-status", {"data": {"leave_ids": [0, "x"]}}, "manager"
    yield "manager leaves ok", "POST", base + "leave/update-status", {"data": {"leave_ids": [1], "leave_status": 1}}, "manager"
    good = {"task_statement": "Gold task", "description": "d", "due_date": "2026-12-30", "assignment_date": "2026-12-01", "task_status": 1, "employee_id": [2, 7]}
    for name, body in (("none", {}), ("other", {"modal_id": "zz"}), ("add empty", {"modal_id": "add"}), ("add", {"modal_id": "add", **good}),
                       ("add no assignment", {"modal_id": "add", **{k: v for k, v in good.items() if k != "assignment_date"}}),
                       ("add early due", {"modal_id": "add", **good, "due_date": "2026-11-01"}),
                       ("add bad employees", {"modal_id": "add", **good, "employee_id": ["x", 2, None]}),
                       ("sub no parent", {"modal_id": "sub_task", **good}), ("sub", {"modal_id": "sub_task", **good, "task_id": 4}),
                       ("update empty", {"modal_id": "update"}), ("update no id", {"modal_id": "update", **good}),
                       ("update", {"modal_id": "update", **good, "task_id": 5, "task_status": 2}),
                       ("update again", {"modal_id": "update", **good, "task_id": 5, "task_status": 2}),
                       ("update unknown", {"modal_id": "update", **good, "task_id": 999999})):
        yield f"create_task {name}", "POST", base + "create_task", {"data": body}, "manager"
    for name, body in (("same", {"task_id": 4, "task_status": 2}), ("change", {"task_id": 4, "task_status": 3}), ("bad", {"task_id": 0, "task_status": 9})):
        yield f"task status {name}", "POST", base + "update_task_status", {"data": body}, "manager"
    yield "task message bad", "POST", base + "create_task_message", {"data": {"modal_id": "x"}}, "manager"
    yield "task message", "POST", base + "create_task_message", {"data": {"modal_id": "create", "task_id": 4, "message": "hello"}}, "manager"
    yield "task report bad", "POST", base + "create_task_report", {"data": {"modal_id": "update"}}, "manager"
    yield "task report", "POST", base + "create_task_report", {"data": {"task_id": 4, "report": "done"}}, "manager"
    yield "task report update unknown", "POST", base + "create_task_report", {"data": {"task_id": 4, "report": "done", "modal_id": "update", "task_report_id": 999999}}, "manager"
    yield "task report update", "POST", base + "create_task_report", {"data": {"task_id": 4, "report": "done 2", "modal_id": "update", "task_report_id": 1}}, "manager"


def _room_cases(ctx):
    for q in ("", "?page=2&limit=1", "?search=a", "?limit=x"):
        yield f"rooms {q}", "GET", "api/rooms" + q, {}, None
    for name, text in (("none", None), ("bad", "zzzz"), ("room 1", ctx["enc_room"]), ("room 0", ctx["enc_room0"])):
        yield f"room details {name}", "POST", "api/roomDetails", {"data": {"encrypted": text}}, None
    for q in ("", "?room_id=1&check_in=2026-12-01&check_out=2026-12-03&rooms_needed=1", "?room_id=1&check_in=2026-12-05&check_out=2026-12-03&rooms_needed=1",
              "?room_id=999999&check_in=2026-12-01&check_out=2026-12-03&rooms_needed=1"):
        yield f"availability {q}", "GET", "api/check-availability" + q, {}, None
    yield "book none", "POST", "api/book", {"data": {}}, None
    yield "book unknown room", "POST", "api/book", {"data": {"encrypted": ctx["enc_room0"]}}, None
    yield "verify otp none", "POST", "api/verifyotp", {"data": {}}, None
    yield "verify otp", "POST", "api/verifyotp", {"data": {"encrypted": ctx["enc_room"]}}, None
    for company in (1, 2, 0, None):
        yield f"menu items {company}", "POST", "api/getmenuitems", {"data": {"company_detail_id": company}}, None
    for name, body in (("none", {}), ("bad", {"name": 5, "organization": 5}), ("one", {"name": "x"}), ("ok", {"name": "Gold", "mobile": "9000000009", "organization": "kp"}),
                       ("again", {"name": "Gold 2", "mobile": "9000000009", "organization": None}), ("no organization", {"name": "G", "mobile": "9000000008"})):
        yield f"submituser {name}", "POST", "api/submituser", {"data": body}, None
        yield f"feedback {name}", "POST", "api/submitfeedback", {"data": body}, None
    yield "submituser html", "POST", "api/submituser", {"form": {"name": ""}, "headers": {"Accept": "*/*"}}, None
    # never reaches the SMS step
    yield "site order no items", "POST", "api/place_site_order", {"data": {"mobile": "9000000007", "user_id": 1, "vendor_id": 6, "date_time": "2026-11-01 10:00:00", "paid_method": "COD", "order_to": "Home", "address": "x", "name": "Gold", "grand_total": "10"}}, None
    yield "site order empty items", "POST", "api/place_site_order", {"data": {"mobile": "9000000007", "user_id": 1, "vendor_id": 6, "date_time": "2026-11-01 10:00:00", "paid_method": "COD", "order_to": "Home", "address": "x", "name": "Gold", "grand_total": "10", "items": "[]"}}, None
    yield "site order bad item", "POST", "api/place_site_order", {"data": {"mobile": "9000000007", "user_id": 1, "vendor_id": 6, "date_time": "2026-11-01 10:00:00", "paid_method": "COD", "order_to": "Home", "address": "x", "name": "Gold", "grand_total": "10", "items": "[{\"quantiy\":1}]"}}, None
    yield "verify site none", "POST", "api/verify_site_order", {"data": {"order_id": 0}}, None
    yield "verify site wrong", "POST", "api/verify_site_order", {"data": {"order_id": ctx["drv_order"], "customer_otp": "1234567"}}, None


def _end_cases():
    yield "refresh", "POST", "api/auth/refresh", {"data": {}, "capture": "waiter2"}, "waiter"
    yield "refreshed token works", "POST", "api/auth/user-profile", {"data": {"controller": "waiter"}}, "waiter2"
    yield "old token refused", "POST", "api/auth/user-profile", {"data": {"controller": "waiter"}}, "waiter"
    yield "logout", "POST", "api/auth/logout", {"data": {}}, "waiter2"
    yield "logged out", "POST", "api/auth/user-profile", {"data": {"controller": "waiter"}}, "waiter2"


def staff_cases(ctx):
    yield from _login_cases()
    yield from _auth_cases()
    yield from _generic_cases()
    yield from _admin_cases()
    yield from _store_cases()
    yield from _note_cases()
    yield from _manager_cases()
    yield from _room_cases(ctx)
    yield from _end_cases()
