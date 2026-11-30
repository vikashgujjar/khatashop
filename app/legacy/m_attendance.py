"""App\\Models\\Admin of the old Laravel app: attendance calendars, reports and the employee list."""
from __future__ import annotations

import calendar
from datetime import datetime, timedelta

from ..utils import now
from . import kernel, qb
from .m_dashboard import asset
from .parray import auth_attr, auth_user, php_key
from .php import PhpError, coalesce, empty, loose_eq, to_str

USER_TYPES = {1: "admin", 2: "counter_manager", 0: "employee", 3: "store_manager", 4: "waiter", 5: "kitchen",
              6: "executive", 7: "manager", 8: "coordinator"}


def parse_dt(text) -> datetime:
    """Carbon::parse() of a database date / datetime."""
    raw = to_str(text)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%d-%m-%Y",
                "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    raise PhpError(f"Could not parse '{raw}': Failed to parse time string ({raw}) at position 0 ({raw[:1]}): "
                   "The timezone could not be found in the database")


def hours_between(a: datetime, b: datetime) -> int:
    return int(abs((b - a).total_seconds()) / 3600)


def today() -> datetime:
    moment = now()
    return datetime(moment.year, moment.month, moment.day)


def get_monthly_attendance(m, y, userid=None):
    user_id = userid if userid is not None else auth_attr("aspirant_registration_id")
    employee_id = qb.table("aspirant_registration").where("aspirant_registration_id", user_id).value("employee_id")
    month = m if m is not None else now().strftime("%m")
    year = y if y is not None else now().strftime("%Y")
    users = qb.table("aspirant_registration") \
        .leftJoin("designation", "aspirant_registration.designation_id", "=", "designation.designation_id") \
        .select("aspirant_registration.aspirant_registration_id", "aspirant_registration.name", "aspirant_registration.email",
                "aspirant_registration.contact_no", "designation.designation_id", "designation.designation_name",
                "aspirant_registration.user_type", "aspirant_registration.employee_id") \
        .where("aspirant_registration.employee_id", employee_id).get()
    for user in users:
        user["controller"] = USER_TYPES.get(user["user_type"], "unknown")
    attendances = qb.table("attendances1").where("attendances1.employee_id", employee_id) \
        .whereYear("attendances1.punch_time", year).whereMonth("attendances1.punch_time", month) \
        .select("attendances1.punch_time", "attendances1.machine_no").get()
    leaves = qb.table("leave").where("employee_id", user_id).whereYear("date", year).whereMonth("date", month).get()
    designation = users[0]["designation_id"] if users else None
    routine_tasks = []
    if not empty(designation):
        routine_tasks = qb.table("employee_routine_task").where("designation_id", designation).pluck("task_name")
    special = qb.table("employee_special_task").where("employee_id", user_id).whereYear("due_on_date", year) \
        .whereMonth("due_on_date", month) \
        .select("special_task_statement", "due_on_date", "status", "remarks", "employee_special_task_id").get()

    try:
        y_num, m_num = int(to_str(year)), int(to_str(month))
        days = calendar.monthrange(y_num, m_num)[1]
    except (ValueError, calendar.IllegalMonthError):
        raise PhpError("month must be between 0 and 99, " + to_str(month) + " given") from None
    month_name = calendar.month_name[m_num]
    current = today()
    out = []
    task_status = task_remarks = None
    for day in range(1, days + 1):
        moment = datetime(y_num, m_num, day)
        text, day_name = moment.strftime("%Y-%m-%d"), moment.strftime("%A")
        if day_name == "Sunday":
            status, color = "Weekly Off", "#808080"
        else:
            punches = sorted((a for a in attendances if parse_dt(a["punch_time"]).date() == moment.date()),
                             key=lambda a: a["punch_time"])
            if not punches:
                status = "Absent" if moment < current else "No Record"
                color = "#f35421" if status == "Absent" else "#C0C0C0"
            elif len(punches) == 1:
                status, color = "Absent", "#f35421"
            else:
                hours = hours_between(parse_dt(punches[0]["punch_time"]), parse_dt(punches[-1]["punch_time"]))
                if hours >= 8:
                    status, color = "Present", "#46bcaa"
                elif 4 <= hours <= 5:
                    status, color = "Half Present", "#f0ad4e"
                else:
                    status, color = "Absent", "#f35421"
            record = qb.table("routine_task_status").where("employee_id", user_id).whereDate("date", text) \
                .select("routine_task_status", "remarks").first()
            task_status = coalesce(record, "routine_task_status")
            task_remarks = coalesce(record, "remarks")
            if record is not None and not loose_eq(task_status, 1) and moment < current:
                status, color = "Task Not approved", "#4d69fa"
            if loose_eq(task_status, 1) and status == "Task Not approved":
                status, color = "Present", "#46bcaa"
            leave = next((lv for lv in leaves if loose_eq(lv["date"], text)), None)
            if leave:
                if loose_eq(leave["leave_status"], 0):
                    status, color = "Leave Applied", "#000000"
                elif loose_eq(leave["leave_status"], 1):
                    for code, st, cl in ((0, "Leave Approved", "#8716ff"), (1, "First Half Leave Approved", "#0000FF"),
                                         (2, "Second Half Leave Approved", "#FFA500"), (3, "Short Leave Approved", "#FFA500")):
                        if loose_eq(leave["partial_day_leave_type"], code):
                            status, color = st, cl
                            break
                elif loose_eq(leave["leave_status"], 2):
                    status, color = "Leave Rejected", "#FF0000"
        for user in users:
            user["avatar"] = asset("uploads/user_img/avatar.jpg")
            user["month"] = month_name
            user["year"] = year
        data = {"date": text, "day": day_name, "month": month_name, "status": status, "status_color": color}
        if day_name != "Sunday":
            data["routine_task"] = routine_tasks
            data["routine_task_status"] = task_status
            data["routine_task_remark"] = task_remarks
            data["special_task"] = [{"special_task": t["special_task_statement"],
                                     "employee_special_task_id": t["employee_special_task_id"],
                                     "status": t["status"], "remarks": t["remarks"]}
                                    for t in special if loose_eq(t["due_on_date"], text)]
        out.append(data)
    return {"month": month_name, "year": year, "employee_detail": users, "calendar": out}


def get_employee_list(search, controller):
    message = "Employee list retrieved successfully"
    if not any(loose_eq(controller, c) for c in ("admin", "manager")):
        return kernel.json({"message": message, "data": []}, 200)
    q = qb.table("aspirant_registration") \
        .leftJoin("designation", "aspirant_registration.designation_id", "=", "designation.designation_id") \
        .select("aspirant_registration.aspirant_registration_id", "aspirant_registration.employee_id",
                "aspirant_registration.name", "aspirant_registration.email", "aspirant_registration.contact_no",
                "designation.designation_name")
    if not empty(search):
        like = f"%{to_str(search)}%"

        def match(sub):
            sub.where("aspirant_registration.name", "LIKE", like).orWhere("aspirant_registration.email", "LIKE", like) \
                .orWhere("aspirant_registration.contact_no", "LIKE", like) \
                .orWhere("designation.designation_name", "LIKE", like) \
                .orWhere("aspirant_registration.employee_id", "LIKE", like)
        q.where(match)
    if controller == "manager":
        q.where("aspirant_registration.designation_id", "!=", 18)
    user = auth_user()
    q.orderByRaw("aspirant_registration.aspirant_registration_id = ? DESC",
                 [user["aspirant_registration_id"] if user else None])
    users = q.get()
    for row in users:
        row["avatar"] = asset("uploads/user_img/avatar.jpg")
    return kernel.json({"message": message, "data": users}, 200)


def get_monthly_attendance_report(month, year):
    moment = now().replace(tzinfo=None)
    y_num = int(to_str(year)) if year is not None else moment.year
    m_num = int(to_str(month)) if month is not None else moment.month
    # Carbon::createFromDate() takes the current time, a moment after $today was read: today itself is
    # left out of the running month, and on the 1st the month still counts as "future"
    later = moment + timedelta(microseconds=1)
    first = later.replace(year=y_num + (m_num - 1) // 12, month=(m_num - 1) % 12 + 1, day=1)
    if first > moment:
        return {"message": "No records exist for future month."}
    if loose_eq(month, moment.month) and loose_eq(year, moment.year):
        start, end = first, moment
    else:
        start = datetime(first.year, first.month, 1)
        last = calendar.monthrange(first.year, first.month)[1]
        end = datetime(first.year, first.month, last, 23, 59, 59)
    headers, dates = [], []
    day = start
    while day <= end:
        headers.append(day.strftime("%d") + "-" + day.strftime("%A")[:2])
        dates.append(day.strftime("%Y-%m-%d"))
        day += timedelta(days=1)
    employees = qb.table("aspirant_registration").select("employee_id", "name").whereNotNull("employee_id") \
        .orderBy("employee_id").get()
    punches = qb.table("attendances1").select("employee_id", "punch_time").where("machine_no", 101) \
        .whereBetween("punch_time", [start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")]).get()
    by_employee: dict = {}
    for p in punches:
        at = parse_dt(p["punch_time"])
        by_employee.setdefault(php_key(p["employee_id"]), {}).setdefault(at.strftime("%Y-%m-%d"), []).append(at)
    report = []
    for emp in employees:
        row = {"employee_id": emp["employee_id"], "name": emp["name"], "attendance": []}
        mine = by_employee.get(php_key(emp["employee_id"]), {})
        for text in dates:
            times = mine.get(text, [])
            if len(times) < 2:
                row["attendance"].append("A")
                continue
            hours = hours_between(min(times), max(times))
            row["attendance"].append("P" if hours >= 8 else "HP" if 4 <= hours <= 5 else "A")
        report.append(row)
    return {"header": {"title": "M. M. Continental, Mullana, Ambala, Haryana", "status": "STATUS REPORT",
                       "date_range": "from " + start.strftime("%d-%b-%Y") + " to " + end.strftime("%d-%b-%Y")},
            "day_headers": headers, "report": report}
