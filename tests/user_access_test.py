"""Per-user page access ("assign control"): an admin picks the pages and reports of one staff login.

Runs on a fresh copy of the local database (ks_gold_python), never on the real one.
    python tests/user_access_test.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import legacy_compare as lc  # noqa: E402

failures: list[str] = []


def check(label, ok, detail=""):
    print(("  ok   " if ok else "  FAIL ") + label + ("" if ok or not detail else f"  ({detail})"))
    if not ok:
        failures.append(label)


def main() -> None:
    print("Copying the database...")
    lc.clone_databases()
    tmp = Path(tempfile.mkdtemp(prefix="ks_access_"))
    cfg = json.loads((lc.ROOT / "db_config.json").read_text(encoding="utf-8-sig"))
    cfg["database"].update({"name": lc.DB_P, "user": "root", "password": "", "auto_create_tables": True})
    cfg.setdefault("logging", {})["file"] = str(tmp / "app.log")
    (tmp / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    os.environ["KHATASHOP_CONFIG"] = str(tmp / "cfg.json")

    from app import create_app, db
    from app.security import CSRF_SESSION_KEY

    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        admin = db.fetch_one("SELECT aspirant_registration_id AS id, name, email, user_type, company_detail_id AS cid "
                             "FROM aspirant_registration WHERE user_type = 1 AND company_detail_id = 1 LIMIT 1")
    cid = admin["cid"]

    def client_for(person, role="staff"):
        c = app.test_client()
        with c.session_transaction() as s:
            s["user"] = {"id": person["id"], "name": person["name"], "email": person["email"], "user_type": person.get("user_type"),
                         "company_id": cid, "role": role}
            s[CSRF_SESSION_KEY] = "t"
        return c

    boss = client_for(admin)
    print("Admin: Staff Logins form")
    page = boss.get("/staff/new").get_data(as_text=True)
    check("form has the Page access section with every report", "Page access" in page and 'value="report:gst_monthly"' in page
          and 'value="report:daily_sale"' in page and 'value="billing"' in page)
    form = {"_csrf": "t", "name": "Gold Counter", "email": "gold_counter@example.com", "user_type": "2", "contact_no": "",
            "password": "Gold12345", "employee_id": "", "active": "1", "access_mode": "custom"}
    r = boss.post("/staff/new", data={**form, "access": ["tables", "billing", "report:daily_sale", "report:items"]})
    check("login created with chosen pages", r.status_code == 302, r.status_code)
    with app.app_context():
        person = db.fetch_one("SELECT aspirant_registration_id AS id, name, email, user_type FROM aspirant_registration "
                              "WHERE email = 'gold_counter@example.com'")
        saved = json.loads(db.fetch_value("SELECT access FROM ks_user_access WHERE user_id = %s", (person["id"],)) or "[]")
    check("access saved", saved == sorted(["tables", "billing", "report:daily_sale", "report:items"]), saved)
    check("staff list shows Custom access", "Custom access" in boss.get("/staff/").get_data(as_text=True))
    r = boss.post("/staff/new", data={**form, "email": "gold_x@example.com", "access": ["tables", "nonsense"]})
    check("unknown page refused", r.status_code == 422, r.status_code)

    print("That login")
    me = client_for(person)
    nav = me.get("/tables").get_data(as_text=True)
    check("Table View opens", "tv-areas" in nav)
    check("sidebar shows only the chosen report", "Daily Sale" in nav and "Monthly GST Report" not in nav and "Bill Detail" not in nav, "")
    check("Generate Bill opens", me.get("/bills/new").status_code == 200)
    check("Bill Detail is refused", me.get("/bills").status_code == 403)
    check("Dashboard is refused", me.get("/dashboard").status_code == 403)
    check("Menu is refused", me.get("/menu/").status_code == 403)
    r = me.get("/reports/?type=daily_sale")
    check("a chosen report opens", r.status_code == 200, r.status_code)
    gst = me.get("/reports/?type=gst_monthly").get_data(as_text=True)
    check("a report not chosen shows a chosen one instead", "GST" not in re.sub(r"<[^>]+>", " ", gst).split("Report")[0] or
          "Daily sale" in gst, "")
    r = me.get("/reports/export?type=gst_monthly")
    check("export of a report not chosen gives a chosen one", r.status_code == 200 and "gst" not in r.headers.get("Content-Disposition", "").lower(),
          r.headers.get("Content-Disposition"))
    with app.test_request_context():
        from app.roles import home_endpoint
        check("after sign-in it lands on Table View (no Dashboard)", home_endpoint({**person, "id": person["id"], "role": "staff",
                                                                                     "company_id": cid}) == "tables.index")

    print("Changes apply at once, reset, own access")
    edit = {**form, "password": "", "access_mode": "custom", "access": ["tables", "billing", "bills", "report:gst_monthly"]}
    boss.post(f"/staff/{person['id']}", data=edit)
    check("new tick works on the next click", me.get("/bills").status_code == 200)
    check("report now allowed", "Monthly GST" in me.get("/tables").get_data(as_text=True))
    boss.post(f"/staff/{person['id']}", data={**form, "password": "", "access_mode": "role"})
    with app.app_context():
        check("back to role: row removed", not db.fetch_value("SELECT COUNT(*) AS n FROM ks_user_access WHERE user_id = %s", (person["id"],), 0))
    check("role defaults again (Counter Manager may open Bill Detail)", me.get("/bills").status_code == 200 and me.get("/dashboard").status_code == 200)
    r = boss.post(f"/staff/{admin['id']}", data={"_csrf": "t", "name": admin["name"], "email": admin["email"], "user_type": "1",
                                                 "password": "", "active": "1", "access_mode": "custom", "access": ["tables"]})
    with app.app_context():
        check("an admin cannot change their own access", not db.fetch_value("SELECT COUNT(*) AS n FROM ks_user_access WHERE user_id = %s",
                                                                            (admin["id"],), 0), r.status_code)
    check("own form says so", "cannot change your own access" in boss.get(f"/staff/{admin['id']}").get_data(as_text=True))

    print("Super admin, roles not edited")
    with app.app_context():
        sup = db.fetch_one("SELECT id, name, email FROM ks_super_admin LIMIT 1")
    if sup:
        root = client_for({**sup, "user_type": None}, role="super")
        r = root.post(f"/admin/restaurants/{cid}/staff/{person['id']}", data={**form, "password": "", "access_mode": "custom",
                                                                              "access": ["kitchen"]})
        check("super admin can set a login's access", r.status_code == 302 and me.get("/kitchen").status_code == 200
              and me.get("/tables").status_code == 403, r.status_code)
        check("super admin form shows Page access", "Page access" in root.get(f"/admin/restaurants/{cid}/staff/{person['id']}").get_data(as_text=True))
    else:
        print("  skip (no super admin in this database)")
    with app.app_context():
        waiter = db.fetch_one("SELECT aspirant_registration_id AS id, name, email, user_type FROM aspirant_registration "
                              "WHERE user_type = 4 AND company_detail_id = %s LIMIT 1", (cid,))
    if waiter:
        w = client_for(waiter)
        check("a waiter nobody edited keeps the role pages", w.get("/tables").status_code == 200 and w.get("/bills/new").status_code == 403)
    print()
    print("ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
