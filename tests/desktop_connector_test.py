"""The desktop app's sync connector, now served by the web app at /desktop/v1.

Starts the web app on a fresh copy of the local database (port 5010) and drives it with the desktop
app's own code (khatashop_desktop/desktop: SyncClient, Store, bill calculation), as a counter PC would:
sign in, download the menu, make offline bills, upload them, download bill history, sign out.
    python tests/desktop_connector_test.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import legacy_compare as lc  # noqa: E402

DESKTOP = lc.ROOT.parent / "khatashop_desktop"
PORT = 5010
SERVER = f"http://127.0.0.1:{PORT}"
EMAIL, PASSWORD = "gold_desktop@example.com", "GoldDesk123"
failures: list[str] = []


def check(label, ok, detail=""):
    print(("  ok   " if ok else "  FAIL ") + label + ("" if ok or not detail else f"  ({detail})"))
    if not ok:
        failures.append(label)


def main() -> None:
    print("Copying the database...")
    lc.clone_databases()
    tmp = Path(tempfile.mkdtemp(prefix="ks_desktop_"))
    cfg = json.loads((lc.ROOT / "db_config.json").read_text(encoding="utf-8-sig"))
    cfg["database"].update({"name": lc.DB_P, "user": "root", "password": "", "auto_create_tables": True})
    cfg["app"].update({"port": PORT, "host": "127.0.0.1"})
    cfg.setdefault("logging", {})["file"] = str(tmp / "app.log")
    (tmp / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")

    sys.path.insert(0, str(lc.ROOT))
    os.environ["KHATASHOP_CONFIG"] = str(tmp / "cfg.json")
    from app.core.passwords import hash_password
    company = int(lc.mysql("SELECT C.company_detail_id FROM company_detail C WHERE C.abbreviation <> '' AND EXISTS "
                           "(SELECT 1 FROM bill_payment_mode P WHERE P.company_detail_id = C.company_detail_id) "
                           "ORDER BY 1 LIMIT 1", lc.DB_P).strip())
    lc.mysql(f"INSERT INTO aspirant_registration (company_detail_id, employee_id, password, name, email, contact_no, active, "
             f"user_type, created, updated) VALUES ({company}, 0, '{hash_password(PASSWORD, rounds=4)}', 'Gold Desk', "
             f"'{EMAIL}', '', 1, 2, NOW(), NOW())", lc.DB_P)

    server = subprocess.Popen([sys.executable, "run.py", "--dev"], cwd=lc.ROOT, env=dict(os.environ),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        lc.wait_up(PORT, "/login")
        run_checks(company, tmp)
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(server.pid)], capture_output=True)
    print()
    print("ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
    sys.exit(1 if failures else 0)


def raw(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(SERVER + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def run_checks(company: int, tmp: Path) -> None:
    os.environ["KHATASHOP_DESKTOP_HOME"] = str(tmp / "desktop_home")
    sys.path.insert(0, str(DESKTOP))
    from desktop.localweb import LocalApp
    from desktop.settings import Settings
    from desktop.store import Store
    from desktop.syncer import SyncClient, SyncError

    print("Connector on the web app's own address")
    status, body = raw("GET", "/desktop/v1/ping")
    check("ping answers without sign-in", status == 200 and body.get("service") == "khatashop-desktop-sync", body)
    status, body = raw("GET", "/desktop/v1/catalog")
    check("catalog without a token is refused", status == 401 and body.get("code") == "signed_out", body)
    status, body = raw("GET", "/desktop/v1/catalog", token="made-up-token")
    check("a made-up token is refused", status == 401, body)
    status, body = raw("POST", "/desktop/v1/login", {"email": EMAIL, "password": "wrong"})
    check("wrong password is refused", status == 401 and body.get("code") == "bad_login", body)
    status, body = raw("GET", "/desktop/v1/../../db_config.json")
    check("no files can be read through it", status in (400, 404), status)

    (tmp / "desktop_home").mkdir(exist_ok=True)
    settings = Settings(tmp / "desktop_home" / "settings.json")
    store = Store(tmp / "desktop_home" / "khatashop.db")
    client = SyncClient(settings, store)
    print("The desktop app's own sync code")
    result = client.login(SERVER, EMAIL, PASSWORD, "Gold Counter")
    token = store.get("token")
    check("desktop app signs in (sync address left empty)", bool(token) and
          settings.sync_url == SERVER + "/desktop/v1", f"{result} {settings.sync_url}")
    client.pull_catalog(images=True)
    cat = store.catalog()
    check("menu, payment modes downloaded", cat.get("items") and cat.get("payment_modes"), {k: len(v) for k, v in cat.items() if isinstance(v, list)})
    check("staff sign-in check works", client.verify(EMAIL, PASSWORD)["can_bill"])

    web = LocalApp.__new__(LocalApp)
    web.store = store
    items = cat["items"][:2]
    modes = cat["payment_modes"]
    user = {"id": None, "name": "Gold Desk"}
    bills = []
    for payload in ({"lines": [{"item_id": items[0]["id"], "quantity": 2}], "order_type": 1},
                    {"lines": [{"item_id": i["id"], "quantity": 1} for i in items], "order_type": 2,
                     "container": {"enabled": True, "mode": "percent", "value": "10"}}):
        quote = web.build_bill(payload)
        moment = time.strftime("%Y-%m-%dT%H:%M:%S")
        bill = {**quote, "created": moment, "billing_date": moment[:10], "customer_name": "Offline Gold",
                "customer_phone": "", "payment_mode_id": modes[0]["id"], "payment_mode": modes[0]["name"],
                "counter_name": user["name"], "user_id": None}
        payments = []
        if payload["order_type"] == 2 and len(modes) > 1:   # split across two modes
            total = Decimal(quote["total"])
            half = (total / 2).quantize(Decimal("1"))
            payments = [{"payment_mode_id": modes[0]["id"], "mode": modes[0]["name"], "amount": half},
                        {"payment_mode_id": modes[1]["id"], "mode": modes[1]["name"], "amount": total - half}]
        bills.append(store.add_offline_bill(bill, quote["lines"], payments))
    pending = store.pending_payloads()
    check("two offline bills waiting on the computer", len(pending) == 2, len(pending))
    pushed = client.push_pending()
    numbers = [b["bill_no"] for b in store._all("SELECT bill_no FROM bills WHERE status = 'synced' AND source = 'offline'")]  # noqa: SLF001
    check("offline bills uploaded and got real bill numbers", len(numbers) == 2 and all(numbers), f"{pushed} {numbers}")
    rows = lc.mysql(f"SELECT B.bill_no, B.order_placement_type, B.total FROM bill B JOIN ks_desktop_bill D USING (bill_id) "
                    f"WHERE B.company_detail_id = {company} ORDER BY B.bill_id", lc.DB_P).strip().splitlines()
    check("they are in the live bill tables", len(rows) == 2 and rows[1].split("\t")[1] == "2", rows)
    status, again = raw("POST", "/desktop/v1/bills", {"bills": pending}, token=token)
    check("sending the same bills again does not duplicate them", status == 200 and all(r.get("already") for r in again["results"]),
          again)
    bad = dict(pending[0], uuid="00000000-0000-4000-8000-000000000001", grand_total="1.00")
    status, res = raw("POST", "/desktop/v1/bills", {"bills": [bad]}, token=token)
    check("a bill with a wrong total is refused", status == 200 and res["results"][0]["status"] == "rejected", res)
    got = client.pull_bills()
    check("bill history comes down for offline reports", got >= 2, got)
    status, ids = raw("GET", "/desktop/v1/bill-ids", token=token)
    check("bill ids for clean-up", status == 200 and len(ids.get("ids", [])) >= 2, status)
    client.logout()
    status, body = raw("GET", "/desktop/v1/catalog", token=token)
    check("after sign-out the computer's token no longer works", status == 401, body)
    try:
        client.request("GET", "/catalog")
        check("signed-out client is refused", False)
    except SyncError:
        check("signed-out client is refused", True)
    except Exception as exc:  # noqa: BLE001 - token removed locally
        check("signed-out client is refused", True, str(exc))
    status, _ = raw("POST", "/bills", {"x": 1})
    check("web app pages still need their normal sign-in", status in (302, 401, 403, 404, 405), status)


if __name__ == "__main__":
    main()
