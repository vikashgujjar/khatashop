"""Crud_model::get_dashboard_data_admin() of the old Laravel app: the dashboard of each staff role.

The PHP function repeats one block per role with small changes; the shared parts are written once
here and every difference is kept (filters on vendor / payment / delivered status, which keys exist).
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta

from ..utils import now
from . import qb
from .parray import PhpArray, auth_attr, current_request
from .php import PhpError, php_round, to_number

RAW = qb.raw
DELIVERED = "JSON_CONTAINS(status, '{\"status\": \"delivered\"}')"
FEEDBACK_FIELDS = ("choice_of_menu", "food_quality", "service", "atmosphere")


def asset(path: str) -> str:
    lreq = current_request()
    return (lreq.root if lreq is not None else "") + "/" + path.strip("/")


def _guest_monthly():
    return qb.table("guest").select(RAW("DATE_FORMAT(created, '%M') as Month"), RAW("COUNT(guest_id) as count")) \
        .where("created", ">=", RAW("DATE_SUB(NOW(), INTERVAL 6 MONTH)")) \
        .groupBy(RAW("DATE_FORMAT(created, '%M')")).orderBy(RAW("MIN(created)"), "asc").get()


def _privilege_cards():
    return qb.table("guest as G").select("P.privilege_card_name", RAW("COUNT(G.guest_id) as count")) \
        .join("privilege_card_detail as PCD", "G.guest_id", "=", "PCD.guest_id") \
        .join("privilege_card as P", "P.privilege_card_id", "=", "PCD.privilege_card_id") \
        .where("PCD.created", ">=", RAW("DATE_SUB(NOW(), INTERVAL 6 MONTH)")) \
        .groupBy("PCD.privilege_card_id", "P.privilege_card_name").get()


def _guest_feedback_monthly():
    # computed by the PHP code but never returned; the query still runs
    return qb.table("guest_comment_card").select(RAW("DATE_FORMAT(created_at, '%M') as Month"),
                                                 RAW("COUNT(guest_comment_card_id) as count")) \
        .where("created_at", ">=", RAW("DATE_SUB(NOW(), INTERVAL 6 MONTH)")) \
        .groupBy(RAW("YEAR(created_at), MONTH(created_at)")).orderBy(RAW("MIN(created_at)"), "asc").get()


def _orders_monthly(extra=None):
    q = qb.table("orders").select(RAW("DATE_FORMAT(created_at, '%M') as Month"), RAW("COUNT(order_id) as count"),
                                  RAW("SUM(grand_total) as total_sales")) \
        .where("created_at", ">=", RAW("DATE_SUB(NOW(), INTERVAL 6 MONTH)"))
    if extra:
        extra(q)
    return q.groupBy(RAW("YEAR(created_at), MONTH(created_at)")).orderBy(RAW("MIN(created_at)"), "asc").get()


def _feedback_graph():
    graph = PhpArray()
    for field in FEEDBACK_FIELDS:
        rating = (f"\n                            CASE\n                                WHEN {field} = 1 THEN 'NILL'\n"
                  f"                                WHEN {field} = 2 THEN 'FAIR'\n                                WHEN {field} = 3 THEN 'GOOD'\n"
                  f"                                WHEN {field} = 4 THEN 'EXCELLENT'\n                            END as rating\n                        ")
        graph[field] = qb.table("guest_comment_card").select(RAW(rating), RAW("COUNT(*) as total")).groupBy("rating").get()
    return graph


def _birthdays():
    rows = qb.table("aspirant_registration as AR").join("designation as D", "D.designation_id", "=", "AR.designation_id") \
        .select("AR.name", "D.designation_name", "AR.dob").whereNotNull("dob") \
        .whereRaw("DATE_FORMAT(dob, '%m-%d') >= DATE_FORMAT(NOW(), '%m-%d')") \
        .whereRaw("DATE_FORMAT(dob, '%m-%d') <= DATE_FORMAT(DATE_ADD(NOW(), INTERVAL 7 DAY), '%m-%d')") \
        .orderByRaw("DATE_FORMAT(dob, '%m-%d')").get()
    today = now().date()
    for item in rows:
        try:
            born = datetime.strptime(str(item["dob"])[:10], "%Y-%m-%d").date()
        except ValueError:
            raise PhpError("The separation symbol could not be found")
        this_year = _with_year(born, today.year)
        if this_year == today:
            item["dob_status"] = "Today"
        elif this_year == today + timedelta(days=1):
            item["dob_status"] = "Tomorrow"
        else:
            item["dob_status"] = f"{this_year.day:02d} {calendar.month_name[this_year.month]}"
        item["avatar"] = asset("uploads/user_img/avatar.jpg")
    return rows


def _with_year(day: date, year: int) -> date:
    """Carbon ->year(): 29 February in a non-leap year overflows to 1 March."""
    try:
        return day.replace(year=year)
    except ValueError:
        return date(year, 3, 1)


def _employee_list():
    rows = qb.table("aspirant_registration as AR").join("designation as D", "D.designation_id", "=", "AR.designation_id") \
        .select("AR.employee_id", "AR.name", "D.designation_name", "AR.dob").get()
    for row in rows:
        row["avatar"] = asset("uploads/user_img/avatar.jpg")
    return rows


def _leave_applied():
    rows = qb.table("leave").join("aspirant_registration", "leave.employee_id", "=", "aspirant_registration.aspirant_registration_id") \
        .leftJoin("designation", "aspirant_registration.designation_id", "=", "designation.designation_id") \
        .leftJoin("leave_type", "leave.leave_type_id", "=", "leave_type.leave_type_id") \
        .select("leave.leave_id", "aspirant_registration.name as employee_name", "aspirant_registration.email",
                "designation.designation_name", "leave_type.leave_type_name", "leave.partial_day_leave_type",
                "leave.leave_status", "leave.date", "leave.time_in", "leave.time_out") \
        .orderBy("leave.created_at", "desc").get()
    return [{"leave_id": r["leave_id"], "avatar": asset("uploads/user_img/avatar.jpg"), "employee_name": r["employee_name"],
             "email": r["email"], "designation": r["designation_name"], "leave_type": r["leave_type_name"],
             "date": r["date"], "time_in": r["time_in"], "time_out": r["time_out"]} for r in rows]


def _excellent_reviews():
    def any_four(q):
        q.where("choice_of_menu", 4).orWhere("food_quality", 4).orWhere("service", 4).orWhere("courtesys", 4) \
            .orWhere("atmosphere", 4).orWhere("decor", 4).orWhere("ambience", 4).orWhere("cleanliness", 4)
    rows = qb.table("guest_comment_card as GCC").join("guest as G", "G.guest_id", "=", "GCC.guest_id") \
        .select("name", "contact_no").where(any_four).get()
    for row in rows:
        row["avatar"] = asset("uploads/user_img/avatar.jpg")
    return rows


def _month_count(table: str, column: str, month: int, year: int, extra=None) -> int:
    q = qb.table(table).whereMonth(column, month).whereYear(column, year)
    if extra:
        extra(q)
    return q.count()


def _change(current, last):
    """($current - $last) / max($last, 1) * 100 with PHP's int/float rules."""
    divisor = max(last, 1)
    diff = current - last
    value = diff // divisor if isinstance(diff, int) and diff % divisor == 0 else diff / divisor
    return value * 100


def _months():
    moment = now()
    last = (moment.replace(day=1) - timedelta(days=1))
    # Carbon subMonth() keeps the day; only month / year are used here
    return moment.month, moment.year, last.month, last.year


def _sum(q, column):
    """->sum($col): the database value, or 0 when the result is empty / "0"."""
    value = q.sum(column)
    return value if value not in (None, "", "0", 0) else 0


def get_dashboard_data_admin(controller, page):
    if page != "dashboard":
        return None
    if controller in ("counter_manager", "manager", "coordinator", "admin"):
        guest_monthly = _guest_monthly()
        privilege_cards = _privilege_cards()
        _guest_feedback_monthly()
        company = None
        if controller == "coordinator":
            company = auth_attr("company_detail_id")
            orders_monthly = _orders_monthly(lambda q: q.where("vendor_id", company).where("payment_status", "1").whereRaw(DELIVERED))
        elif controller == "admin":
            orders_monthly = _orders_monthly(lambda q: q.whereNotIn("vendor_id", [6, 8]).where("payment_status", "1").whereRaw(DELIVERED))
        else:
            orders_monthly = _orders_monthly()
        quarterly = None
        if controller == "admin":
            quarterly = _quarterly_orders()
        feedback_graph = _feedback_graph()
        birthdays = _birthdays()
        employees = _employee_list()
        leaves = _leave_applied()
        reviews = _excellent_reviews()
        cur_m, cur_y, last_m, last_y = _months()
        cur_guests = _month_count("guest", "created", cur_m, cur_y)
        last_guests = _month_count("guest", "created", last_m, last_y)
        cur_priv = _month_count("privilege_card_detail", "created", cur_m, cur_y)
        last_priv = _month_count("privilege_card_detail", "created", last_m, last_y)
        cur_fb = _month_count("guest_comment_card", "created_at", cur_m, cur_y)
        last_fb = _month_count("guest_comment_card", "created_at", last_m, last_y)
        if controller == "coordinator":
            cur_orders = qb.table("orders").where("payment_status", "1").whereRaw(DELIVERED).where("vendor_id", company).count()
            last_orders = _month_count("orders", "created_at", last_m, last_y, lambda q: q.where("vendor_id", company))
        elif controller == "admin":
            cur_orders = qb.table("orders").where("payment_status", "1").whereRaw(DELIVERED).whereNotIn("vendor_id", [6, 8]).count()
            last_orders = _month_count("orders", "created_at", last_m, last_y)
        else:
            cur_orders = _month_count("orders", "created_at", cur_m, cur_y)
            last_orders = _month_count("orders", "created_at", last_m, last_y)
        item_sales = None
        if controller in ("coordinator", "admin"):
            q = qb.table("order_items as oi").join("orders as o", "oi.order_id", "=", "o.order_id").where("o.payment_status", 1)
            if controller == "coordinator":
                q.where("o.vendor_id", company)
            else:
                q.whereNotIn("o.vendor_id", [6, 8])
            item_sales = q.whereRaw(DELIVERED).select("oi.item_name", RAW("SUM(oi.quantity) as total_sold")) \
                .groupBy("oi.item_name").orderBy("total_sold", "desc").get()
        data = {
            "counts": {"total_guest": cur_guests, "total_privilege": cur_priv, "total_guest_feedback": cur_fb,
                       "total_orders": cur_orders},
            "percentage_changes": {
                "guest_from_last_month": php_round(_change(cur_guests, last_guests), 2),
                "privilege_from_last_month": php_round(_change(cur_priv, last_priv), 2),
                "feedback_from_last_month": php_round(_change(cur_fb, last_fb), 2),
                "orders_from_last_month": php_round(_change(cur_orders, last_orders), 2)},
        }
        if controller == "coordinator":
            data["graphs"] = {"privilege_cards": privilege_cards, "orders_monthly": orders_monthly, "item_sales": item_sales}
            return data
        graphs = {"guest_monthly": guest_monthly, "privilege_cards": privilege_cards, "guest_feedback": feedback_graph,
                  "orders_monthly": orders_monthly}
        if controller == "admin":
            graphs["quarterly_orders_graph"] = quarterly
            graphs["item_sales"] = item_sales
        data["graphs"] = graphs
        data.update({"upcoming_birthdays": birthdays, "employee_list": employees, "leave_applied": leaves,
                     "guest_excellent_review_list": reviews})
        return data
    if controller in ("store_manager", "employee"):
        guest_monthly = _guest_monthly()
        privilege_cards = _privilege_cards()
        _guest_feedback_monthly()
        orders_monthly = _orders_monthly()
        feedback_graph = _feedback_graph()
        birthdays = _birthdays()
        employees = _employee_list()
        leaves = _leave_applied()
        reviews = _excellent_reviews()
        return {
            "counts": {"total_guest": qb.table("guest").count(), "total_privilege": qb.table("privilege_card_detail").count(),
                       "total_guest_feedback": qb.table("guest_comment_card").count(),
                       "total_orders": qb.table("orders").count()},
            "graphs": {"guest_monthly": guest_monthly, "privilege_cards": privilege_cards, "guest_feedback": feedback_graph,
                       "orders_monthly": orders_monthly},
            "upcoming_birthdays": birthdays, "employee_list": employees, "leave_applied": leaves,
            "guest_excellent_review_list": reviews,
        }
    if controller == "waiter":
        qb.table("bill").count()
        return [{"title": "Procurement", "count": "₹ 150", "url": "procurement"}]
    if controller == "executive":
        return _executive()
    raise PhpError("Undefined variable $data")


def _quarterly_orders():
    rows = qb.table("orders").select(RAW("YEAR(created_at) as year"), RAW("QUARTER(created_at) as quarter"),
                                     RAW("MONTHNAME(created_at) as month"), RAW("MONTH(created_at) as month_no"),
                                     RAW("COUNT(order_id) as total_orders"), RAW("SUM(grand_total) as total_sales")) \
        .whereYear("created_at", now().strftime("%Y")).whereNotIn("vendor_id", [6, 8]).where("payment_status", "1") \
        .whereRaw(DELIVERED).groupBy(RAW("YEAR(created_at)"), RAW("QUARTER(created_at)"), RAW("MONTH(created_at)")) \
        .orderBy(RAW("MONTH(created_at)"), "asc").get()
    quarters = {"Quarter 1": [], "Quarter 2": [], "Quarter 3": [], "Quarter 4": []}
    for item in rows:
        key = "Quarter " + str(item["quarter"])
        quarters.setdefault(key, []).append({"month": item["month"], "total_orders": item["total_orders"],
                                             "total_sales": item["total_sales"]})
    return quarters


def _executive():
    cur_m, cur_y, last_m, last_y = _months()
    today = now().date()
    yesterday = today - timedelta(days=1)
    cur_guests = _month_count("guest", "created", cur_m, cur_y)
    last_guests = _month_count("guest", "created", last_m, last_y)
    guest_change = _change(cur_guests, last_guests)
    sales_today = _sum(qb.table("bills").whereDate("billing_date", today.isoformat()), "grand_total")
    sales_yesterday = _sum(qb.table("bills").whereDate("billing_date", yesterday.isoformat()), "grand_total")
    a, b = to_number(sales_today), to_number(sales_yesterday)
    sales_change = (a - b) / max(b, 1) * 100 if not (isinstance(a, int) and isinstance(b, int)) else _change(a, b)
    bills_today = qb.table("bills").whereDate("billing_date", today.isoformat()).count()
    bills_yesterday = qb.table("bills").whereDate("billing_date", yesterday.isoformat()).count()
    bill_change = _change(bills_today, bills_yesterday)
    orders_this = _month_count("orders", "created_at", cur_m, cur_y)
    orders_last = _month_count("orders", "created_at", last_m, last_y)
    orders_change = _change(orders_this, orders_last)

    def pct(v):
        r = php_round(v, 2)
        return 0 if r == 0 else r

    return {
        "counts": {"total_guest_current_month": cur_guests, "total_sales_today": sales_today,
                   "total_bill_count_today": bills_today, "total_orders": qb.table("orders").count()},
        "percentage_changes": {"guest_from_last_month": pct(guest_change), "sales_from_yesterday": pct(sales_change),
                               "bill_count_from_yesterday": pct(bill_change), "orders_from_last_month": pct(orders_change)},
        "graphs": {
            "guest_monthly": _guest_monthly(),
            "sales_monthly": qb.table("bills").select(RAW("DATE_FORMAT(billing_date, '%M') as Month"),
                                                      RAW("SUM(grand_total) as total_sales"))
            .where("billing_date", ">=", RAW("DATE_SUB(CURDATE(), INTERVAL 6 MONTH)"))
            .groupBy(RAW("DATE_FORMAT(billing_date, '%M')")).orderBy(RAW("MIN(billing_date)"), "asc").get(),
            "orders_monthly": _orders_monthly(),
        },
    }
