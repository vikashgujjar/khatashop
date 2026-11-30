"""ManagerController of the old Laravel app: leaves, organisation tree and the task module."""
from __future__ import annotations

import random
import re
import time

from ..core.passwords import hash_password
from ..utils import now
from . import ldb, qb
from .c_customer import uploads_dir
from .c_staff import action, inp
from .kernel import json
from .m_dashboard import asset as _asset
from .parray import PhpArray, auth_attr, php_key
from .php import PhpFatal, coalesce, empty, loose_eq, to_str
from .validation import validate

C = "ManagerController"


def _now() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


def asset(path) -> str:
    """asset(): full URLs stay as they are."""
    return path if re.match(r"^(https?:)?//", to_str(path)) else _asset(to_str(path))


def _errors(v, status=200):
    return json({"errors": v.messages()}, status)


# ----------------------------------------------------------------------------------------- leaves ---

@action("get_partial_day_leave_type", C)
def get_partial_day_leave_type(lreq, *_):
    return PhpArray({"": "Select Partial Day Leave Type", "0": "Full Day", "1": "First Half", "2": "Second Half",
                     "3": "Short Leave"})


@action("getLeaveStatusOptions", C)
def get_leave_status_options(lreq, *_):
    return json(PhpArray({"": "Select", "0": "Pending", "1": "Approved", "2": "Rejected"}))


@action("bulkUpdateStatus", C)
def bulk_update_status(lreq, *_):
    v = validate(lreq.all(), {"leave_ids": "required|array|min:1", "leave_ids.*": "integer|exists:leave,leave_id",
                              "leave_status": "required|in:0,1,2"})
    if v.fails():
        return json({"message": "Validation failed.", "errors": v.messages()}, 422)
    updated = qb.table("leave").whereIn("leave_id", inp(lreq, "leave_ids")) \
        .update({"leave_status": inp(lreq, "leave_status"), "updated_at": _now()})
    return json({"message": "Leave status updated for selected IDs.", "updated_rows": updated})


@action("run", C)
def run(lreq, *_):
    """Inserts one fixed employee (a leftover seeder)."""
    designation = qb.table("designation").pluck("designation_id", "designation_name").get("Front Office Manager")
    if not empty(designation):
        stamp = _now()
        qb.table("aspirant_registration").insert({
            "employee_id": 1002, "name": "Parmjeet Singh", "designation_id": designation,
            "email": "parmjeet.singh@example.com", "contact_no": "98" + str(random.randint(10000000, 99999999)),
            "dob": "1990-01-01", "password": hash_password("password"), "active": 1, "email_active": 1,
            "contact_no_active": 1, "user_type": 1, "email_verified_at": stamp, "created": stamp, "updated": stamp})
    return None


@action("employee_pyramid", C)
def employee_pyramid(lreq, *_):
    me = auth_attr("employee_id")
    relations = qb.table("organisational_structure").get()

    def below(employee):
        direct = [r["subordinate_id"] for r in relations if loose_eq(r["employee_id"], employee)]
        out = list(direct)
        for sub in direct:
            out += below(sub)
        return out
    ids = [me] + below(me)
    employees = qb.table("aspirant_registration as ar") \
        .join("organisational_structure as os", "ar.employee_id", "=", "os.subordinate_id") \
        .leftJoin("designation as d", "ar.designation_id", "=", "d.designation_id") \
        .select("ar.employee_id", "ar.name", "d.designation_name", "ar.email", "ar.contact_no", "os.employee_id as manager_id") \
        .whereIn("ar.employee_id", ids).get()
    top = qb.table("aspirant_registration as ar").leftJoin("designation as d", "ar.designation_id", "=", "d.designation_id") \
        .select("ar.employee_id", "ar.name", "d.designation_name", "ar.email", "ar.contact_no", qb.raw("NULL as manager_id")) \
        .where("ar.employee_id", me).first()
    if top:
        employees.append(top)

    def tree(manager):
        return [{"employee_id": e["employee_id"], "name": e["name"], "avatar": _asset("uploads/user_img/avatar.jpg"),
                 "designation": e["designation_name"], "email": e["email"], "contact_no": e["contact_no"],
                 "subordinates": tree(e["employee_id"])}
                for e in employees if type(e["manager_id"]) is type(manager) and e["manager_id"] == manager]
    return json(tree(None))


# ------------------------------------------------------------------------------------------ tasks ---

STATUS_NAMES = {1: "To Do", 2: "In Progress", 3: "Completed"}
FIELD_NAMES = {"task_statement": "Task Statement", "description": "Description", "assignment_date": "Assignment Date",
               "due_date": "Due Date", "task_status": "Task Status"}


def _status_name(status) -> str:
    return STATUS_NAMES.get(php_key(status), "Unknown")


def _system_message(task_id, message) -> None:
    qb.table("task_message").insert({"task_id": task_id, "employee_id": auth_attr("employee_id"), "message": message,
                                     "message_type": 1, "created_at": _now(), "updated_at": _now()})


@action("update_task_status", C)
def update_task_status(lreq, *_):
    v = validate(lreq.all(), {"task_id": "required|integer|exists:task,task_id", "task_status": "required|integer|in:1,2,3"})
    if v.fails():
        return _errors(v)
    task_id, status = inp(lreq, "task_id"), inp(lreq, "task_status")
    existing = qb.table("task").select("task_status").where("task_id", task_id).first()
    if not existing:
        return json({"message": "Task not found."}, 404)
    if not loose_eq(existing["task_status"], status):
        if qb.table("task").where("task_id", task_id).update({"task_status": status, "updated_at": _now()}):
            _system_message(task_id, f"Task Status updated from '{_status_name(existing['task_status'])}' to "
                                     f"'{_status_name(status)}'")
            return json({"message": "Task status updated successfully."})
    return json({"message": "No changes made or task status is already the same."})


def _valid_employees(lreq):
    errors, valid = PhpArray(), []
    values = inp(lreq, "employee_id")
    pairs = values.items() if isinstance(values, dict) else enumerate(values)
    for index, employee in pairs:
        v = validate({"employee_id": employee}, {"employee_id": "required|integer|distinct"})
        if v.fails():
            errors[f"employee_id.{index}"] = v.first()
        else:
            valid.append(employee)
    return errors, valid


def _in_transaction(work):
    """DB::beginTransaction() ... catch (\\Exception $e) { rollBack; answer with the message }"""
    ldb.begin()
    try:
        return work()
    except Exception as exc:  # noqa: BLE001
        ldb.rollback()
        return json({"error": "Something went wrong", "details": str(exc)})
    except BaseException:
        ldb.rollback()
        raise


@action("create_task", C)
def create_task(lreq, *_):
    modal = inp(lreq, "modal_id")
    rules = {"task_statement": "required|string", "description": "required|string",
             "due_date": "required|date|after_or_equal:assignment_date"}
    if loose_eq(modal, "update"):
        rules.update({"task_status": "nullable|integer", "task_id": "nullable|integer", "employee_id": "required|array|min:1"})
    elif loose_eq(modal, "add") or loose_eq(modal, "sub_task"):
        rules.update({"task_status": "required|integer", "employee_id": "required|array|min:1"})
        if loose_eq(modal, "sub_task"):
            rules["task_id"] = "required|integer|exists:task,task_id"
    else:
        return None
    v = validate(lreq.all(), rules)
    if v.fails():
        return _errors(v)
    errors, valid = _valid_employees(lreq)
    if errors:
        return json({"errors": errors}, 422)
    if loose_eq(modal, "update"):
        return _in_transaction(lambda: _update_task(lreq, valid))
    return _in_transaction(lambda: _add_task(lreq, valid, loose_eq(modal, "sub_task")))


def _task_values(lreq) -> dict:
    assignment = inp(lreq, "assignment_date")
    return {"task_statement": inp(lreq, "task_statement"), "description": inp(lreq, "description"),
            "assignment_date": assignment if assignment is not None else now().strftime("%Y-%m-%d"),
            "due_date": inp(lreq, "due_date"), "task_status": inp(lreq, "task_status")}


def _update_task(lreq, valid):
    task_id = inp(lreq, "task_id")
    if not empty(task_id):
        existing = qb.table("task").where("task_id", task_id).first()
        prefix = "Sub " if existing and not loose_eq(existing["sub_task_of"], 0) else ""
        updates = _task_values(lreq)
        qb.table("task").where("task_id", task_id).update(updates)
        for field, new in updates.items():
            old = coalesce(existing, field)
            if loose_eq(old, new):
                continue
            name = FIELD_NAMES[field]
            if field == "task_status":
                message = f"{prefix}{name} updated from '{_status_name(old)}' to '{_status_name(new)}'"
            elif field == "description":
                message = f"{prefix}{name} updated"
            else:
                message = f"{prefix}{name} updated from '{to_str(old)}' to '{to_str(new)}'"
            _system_message(task_id, message)
        current = qb.table("task_team").where("task_id", task_id).pluck("employee_id")
        have, want = {to_str(e) for e in current}, {to_str(e) for e in valid}
        add = [e for e in valid if to_str(e) not in have]
        remove = [e for e in current if to_str(e) not in want]
        if add:
            qb.table("task_team").insert([{"task_id": task_id, "employee_id": e, "created_at": _now(), "updated_at": _now()}
                                          for e in add])
            _system_message(task_id, "Employees added to task")
        if remove:
            qb.table("task_team").where("task_id", task_id).whereIn("employee_id", remove).delete()
            _system_message(task_id, "Employees removed from task")
    ldb.commit()
    return json({"success": True, "message": "Task created successfully." if empty(task_id) else "Task updated successfully.",
                 "task_id": task_id})


def _add_task(lreq, valid, sub: bool):
    values = {"task_created_by": auth_attr("employee_id"), **_task_values(lreq)}
    parent = inp(lreq, "task_id")
    values["sub_task_of"] = parent if parent is not None else 0
    task_id = qb.table("task").insertGetId(values)
    qb.table("task_team").insert([{"task_id": task_id, "employee_id": e} for e in valid])
    ldb.commit()
    _system_message(task_id, ("Sub-task" if sub else "Task") + " created: Task statement: " + to_str(values["task_statement"]))
    return json({"success": True, "message": ("Sub Task" if sub else "Task") + " created successfully.", "task_id": task_id})


def _tasks():
    return qb.table("task").join("task_team", "task_team.task_id", "=", "task.task_id") \
        .join("aspirant_registration", "task_team.employee_id", "=", "aspirant_registration.employee_id") \
        .join("task_status", "task.task_status", "=", "task_status.task_status_id") \
        .select("task.task_id", "task.task_statement", "task.description", "task.assignment_date", "task.due_date",
                "task_status.task_status_name", "task_team.employee_id", "aspirant_registration.name")


def _grouped(rows, statement_key: str) -> list:
    grouped: dict = {}
    for row in rows:
        task = grouped.setdefault(row["task_id"], {
            "task_id": row["task_id"], statement_key: row["task_statement"], "description": row["description"],
            "assignment_date": row["assignment_date"], "due_date": row["due_date"],
            "task_status": row["task_status_name"], "employees": []})
        task["employees"].append(to_str(row["name"]))
    for task in grouped.values():
        task["employees"] = ",".join(task["employees"])
    return list(grouped.values())


@action("task_list", C)
def task_list(lreq, *_):
    # the ?status / ?status_id filters are applied to a copy and change nothing
    rows = _tasks().orderBy("task.task_id").where("task.sub_task_of", 0) \
        .where("task.task_created_by", auth_attr("employee_id")).get()
    return json({"success": True, "task": _grouped(rows, "task_statement")})


@action("sub_task_list", C)
def sub_task_list(lreq, *_):
    auth_attr("employee_id")
    rows = _tasks().where("task.sub_task_of", inp(lreq, "task_id")).orderBy("task.task_id").get()
    return json({"success": True, "sub_tasks": _grouped(rows, "sub_task_statement")})


@action("getTaskStatuses", C)
def get_task_statuses(lreq, *_):
    out = PhpArray()
    for row in qb.table("task_status").select("task_status_id", "task_status_name").orderBy("task_status_id").get():
        out[row["task_status_id"]] = row["task_status_name"]
    return json(out)


@action("employeeSelectSearch", C)
def employee_select_search(lreq, *_):
    search = lreq.input("search", "")
    q = qb.table("aspirant_registration") \
        .leftJoin("designation", "aspirant_registration.designation_id", "=", "designation.designation_id") \
        .select("aspirant_registration.aspirant_registration_id", "aspirant_registration.employee_id",
                "aspirant_registration.name", "aspirant_registration.email", "aspirant_registration.contact_no",
                "designation.designation_name")
    if not empty(search):
        like = f"%{to_str(search)}%"
        q.where(lambda s: s.where("aspirant_registration.name", "LIKE", like)
                .orWhere("aspirant_registration.email", "LIKE", like)
                .orWhere("aspirant_registration.employee_id", "LIKE", like)
                .orWhere("aspirant_registration.contact_no", "LIKE", like)
                .orWhere("designation.designation_name", "LIKE", like))
    else:
        q.limit(10)
    option = PhpArray({" ": "Select Employee"})
    for user in q.get():
        option[to_str(user["employee_id"])] = to_str(user["name"]) if user["name"] is not None else "Unknown"
    return json({"option": option})


@action("taskSelectSearch", C)
def task_select_search(lreq, *_):
    search = lreq.input("search", "")
    q = qb.table("task").join("task_status", "task.task_status", "=", "task_status.task_status_id") \
        .where("task.task_created_by", auth_attr("employee_id")).where("task.sub_task_of", 0) \
        .orderBy("task.created_at", "desc") \
        .select("task.task_id", "task.task_statement", "task.Description", "task.assignment_date", "task.due_date",
                "task_status.task_status_name")
    if not empty(search):
        like = f"%{to_str(search)}%"
        q.where(lambda s: s.where("task.task_id", "LIKE", like).orWhere("task.task_statement", "LIKE", like))
    else:
        q.limit(10)
    option = PhpArray({"0": "Select Task"})
    for row in q.get():
        option[to_str(row["task_id"])] = to_str(row["task_statement"]) if row["task_statement"] is not None else "Unknown"
    return json({"option": option})


def _too_few(method: str):
    from ..core import current_app
    base = current_app.config["KS"]["legacy_api"].get("laravel_base_path") or ""
    sep = "\\" if "\\" in base else "/"
    path = sep.join([base, "vendor", "laravel", "framework", "src", "Illuminate", "Routing", "Controller.php"])
    raise PhpFatal(f"Too few arguments to function App\\Http\\Controllers\\{C}::{method}(), 0 passed in {path} on line 54 "
                   "and exactly 1 expected", "ArgumentCountError")


@action("getBacktask", C)
def get_back_task(lreq, *args):
    if not args:
        _too_few("getBacktask")
    task_id = args[0]
    task = qb.table("task").join("task_status", "task.task_status", "=", "task_status.task_status_id") \
        .where("task.task_id", task_id) \
        .select("task.task_id", "task.task_statement", "task.description", "task.assignment_date", "task.due_date",
                "task_status.task_status_id", "task_status.task_status_name").first()
    if not task:
        return json({"error": "Task not found."}, 404)
    option = PhpArray()
    for row in qb.table("task_team") \
            .join("aspirant_registration", "task_team.employee_id", "=", "aspirant_registration.employee_id") \
            .where("task_team.task_id", task_id) \
            .select("aspirant_registration.employee_id", "aspirant_registration.name").get():
        option[row["employee_id"]] = row["name"]
    status = PhpArray()
    status[task["task_status_id"]] = task["task_status_name"]
    data = {k: task[k] for k in ("task_id", "task_statement", "description", "assignment_date", "due_date")}
    data["task_status"] = status
    return json({"task": data, "employees": {"option": option}})


@action("deletetask", C)
def delete_task(lreq, *args):
    if not args:
        _too_few("deletetask")
    task_id = args[0]
    task = qb.table("task").where("task_id", task_id).first()
    if not task:
        return json({"error": "Task not found."}, 404)
    ldb.begin()
    try:
        qb.table("task_team").where("task_id", task_id).delete()
        qb.table("task").where("task_id", task_id).delete()
        ldb.commit()
        _system_message(task_id, 'Task "' + to_str(task["task_statement"]) + '" Deleted')
        return json({"message": "Task and team deleted successfully.", "success": True})
    except Exception as exc:  # noqa: BLE001
        ldb.rollback()
        return json({"error": "Delete failed.", "details": str(exc)}, 500)
    except BaseException:
        ldb.rollback()
        raise


def _public():
    return uploads_dir().parent


def _save_report_file(lreq) -> str:
    file = lreq.file("link")
    folder = _public() / "task_reports"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{int(time.time())}_{file.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}"
    file.save(str(folder / name))
    return "task_reports/" + name


@action("create_task_report", C)
def create_task_report(lreq, *_):
    employee = auth_attr("employee_id")
    v = validate(lreq.all(), {"task_id": "required|integer|exists:task,task_id", "report": "required|string",
                              "link": "nullable|file|mimes:pdf,doc,docx,xlsx,jpg,png,zip|max:5120",
                              "modal_id": "nullable|string",
                              "task_report_id": "required_if:modal_id,update|integer|exists:task_report,task_report_id"})
    if v.fails():
        return _errors(v, 422)
    path = None
    if inp(lreq, "modal_id") == "update":
        report_id = inp(lreq, "task_report_id")
        report = qb.table("task_report").where("task_report_id", report_id).first()
        if not report:
            return json({"error": "Task report not found."}, 404)
        if lreq.hasFile("link"):
            if not empty(report["link"]):
                from urllib.parse import urlsplit
                relative = urlsplit(to_str(report["link"])).path.lstrip("/")
                old = (_public() / relative).resolve()
                if relative and old.is_file() and _public().resolve() in old.parents:
                    old.unlink()
            path = _save_report_file(lreq)
        else:
            path = report["link"]
        url = asset(path) if not empty(path) else None
        qb.table("task_report").where("task_report_id", report_id).update({
            "task_id": lreq.input("task_id"), "employee_id": employee, "report": lreq.input("report"), "link": url,
            "updated_at": _now()})
        return json({"message": "Task report updated successfully.", "success": True, "task_report_id": report_id,
                     "file_url": url})
    if lreq.hasFile("link"):
        path = _save_report_file(lreq)
    url = asset(path) if not empty(path) else None
    new_id = qb.table("task_report").insertGetId({
        "task_id": lreq.input("task_id"), "employee_id": employee, "report": lreq.input("report"), "link": url,
        "created_at": _now(), "updated_at": _now()})
    return json({"message": "Task report created successfully.", "success": True, "task_report_id": new_id, "file_url": url})


@action("create_task_message", C)
def create_task_message(lreq, *_):
    v = validate(lreq.all(), {"modal_id": "required|string|in:create,update", "task_id": "required|integer|exists:task,task_id",
                              "message": "required|string", "link": "nullable|string"})
    if v.fails():
        return json({"error": "Validation failed", "messages": v.messages()})
    qb.table("task_message").insert({"task_id": inp(lreq, "task_id"), "employee_id": auth_attr("employee_id"),
                                     "message": inp(lreq, "message"), "link": inp(lreq, "link"), "created_at": _now(),
                                     "updated_at": _now()})
    return json({"message": "Task message created successfully.", "success": True})


@action("get_task_messages_by_task_id", C)
def get_task_messages(lreq, *_):
    v = validate(lreq.all(), {"task_id": "required|integer"})
    if v.fails():
        return _errors(v)
    task_id = inp(lreq, "task_id")
    if not qb.table("task").where("task_id", task_id).exists():
        return json({"error": "Task not found"})
    rows = qb.table("task_message").join("task", "task.task_id", "=", "task_message.task_id") \
        .join("aspirant_registration", "task_message.employee_id", "=", "aspirant_registration.employee_id") \
        .select("task_message.task_id", "task_message.task_message_id", "task_message.message", "task_message.link",
                "task_message.created_at", "task_message.updated_at", "task_message.message_type",
                "aspirant_registration.name as employee_name", "task.task_statement", "task_message.employee_id") \
        .orderBy("task_message.created_at", "asc").where("task_message.task_id", task_id).get()
    return json({"task_id": task_id, "messages": rows})


@action("get_task_reports", C)
def get_task_reports(lreq, *_):
    v = validate(lreq.all(), {"task_id": "required|integer"})
    if v.fails():
        return _errors(v, 422)
    task_id = lreq.input("task_id")
    if not qb.table("task").where("task_id", task_id).exists():
        return json({"error": "Task not found"}, 404)
    rows = qb.table("task_report") \
        .join("aspirant_registration", "task_report.employee_id", "=", "aspirant_registration.employee_id") \
        .join("task", "task_report.task_id", "=", "task.task_id") \
        .select("task_report.task_report_id", "task_report.task_id", "task.task_statement", "task_report.employee_id",
                "aspirant_registration.name as employee_name", "task_report.report", "task_report.link",
                "task_report.created_at") \
        .where("task_report.task_id", task_id).orderBy("task_report.created_at", "desc").get()
    return json({"reports": rows, "report_status": 1 if rows else 0})
