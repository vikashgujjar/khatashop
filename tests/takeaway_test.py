"""Pickup / delivery orders with KOT: New Bill -> KOT -> Table View -> more items -> Print Bill -> Settle.

Runs on a fresh copy of the local database (ks_gold_python), never on the real one.
    python tests/takeaway_test.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from decimal import ROUND_HALF_UP, Decimal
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
    tmp = Path(tempfile.mkdtemp(prefix="ks_takeaway_"))
    cfg = json.loads((lc.ROOT / "db_config.json").read_text(encoding="utf-8-sig"))
    cfg["database"].update({"name": lc.DB_P, "user": "root", "password": "", "auto_create_tables": True})
    cfg.setdefault("logging", {})["file"] = str(tmp / "app.log")
    (tmp / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    os.environ["KHATASHOP_CONFIG"] = str(tmp / "cfg.json")

    from app import create_app, db
    from app.security import CSRF_SESSION_KEY
    from app.services import billing

    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()
    with app.app_context():
        company = db.fetch_value(
            "SELECT C.company_detail_id AS c FROM company_detail C WHERE C.abbreviation <> '' AND "
            "EXISTS (SELECT 1 FROM bill_payment_mode P WHERE P.company_detail_id = C.company_detail_id) AND "
            "(SELECT COUNT(*) FROM menu M JOIN menu_category MC USING (menu_category_id) WHERE MC.company_detail_id = C.company_detail_id "
            "AND M.active = 1 AND MC.active = 1) >= 3 ORDER BY C.company_detail_id LIMIT 1")
        user = db.fetch_one("SELECT aspirant_registration_id AS id, name, email, user_type, company_detail_id FROM aspirant_registration "
                            "WHERE company_detail_id = %s AND user_type = 1 LIMIT 1", (company,))
        items = db.fetch_all("SELECT M.item_id, M.rate, M.item_gst FROM menu M JOIN menu_category MC USING (menu_category_id) "
                             "WHERE MC.company_detail_id = %s AND M.active = 1 AND MC.active = 1 ORDER BY M.item_id LIMIT 3", (company,))
        mode = db.fetch_value("SELECT payment_mode_id FROM bill_payment_mode WHERE company_detail_id = %s LIMIT 1", (company,))
        has_container = db.column_exists("bill", "container_charges")
    print(f"Restaurant {company}, staff {user['name']}, items {[i['item_id'] for i in items]}")
    with client.session_transaction() as s:
        s["user"] = {"id": user["id"], "name": user["name"], "email": user["email"], "user_type": user["user_type"],
                     "company_id": company}
        s[CSRF_SESSION_KEY] = "t"
    H = {"X-CSRF-Token": "t"}
    a, b, c = (i["item_id"] for i in items)

    def board():
        return {area["name"]: {t["name"]: t for t in area["tables"]} for area in client.get("/api/tables").get_json()["areas"]}

    def post(url, body):
        r = client.post(url, json=body, headers=H)
        return r.status_code, r.get_json() or {}

    print("New Bill")
    page = client.get("/bills/new?order=pickup").get_data(as_text=True)
    check("New Bill has the KOT & Print button", 'id="kot-order"' in page and "KOT &amp; Print" in page)
    for label, body, want in (
            ("dine-in is refused", {"order_type": "dine_in", "items": [{"item_id": a, "quantity": 1}]}, "Pickup or Delivery"),
            ("no items is refused", {"order_type": "pickup", "items": []}, "at least one item"),
            ("unknown item is refused", {"order_type": "pickup", "items": [{"item_id": 99999999, "quantity": 1}]}, "no longer available"),
            ("bad container is refused", {"order_type": "pickup", "items": [{"item_id": a, "quantity": 1}],
                                          "container": {"enabled": True, "mode": "percent", "value": 150}}, "100%"),
            ("bad phone is refused", {"order_type": "pickup", "items": [{"item_id": a, "quantity": 1}], "customer_phone": "12"}, "mobile number")):
        status, body = post("/api/takeaway/kot", body)
        check(label, status == 422 and want in (body.get("error") or ""), f"{status} {body.get('error')}")
    check("nothing opened by refused orders", "Pickup" not in board())
    r = client.post("/api/takeaway/kot", json={"order_type": "pickup", "items": [{"item_id": a, "quantity": 1}]})
    check("refused without the CSRF token", r.status_code == 403, r.status_code)

    print("Pickup: KOT, more items, bill, settle")
    status, first = post("/api/takeaway/kot", {"order_type": "pickup", "items": [{"item_id": a, "quantity": 2}],
                                               "container": {"enabled": True, "mode": "percent", "value": 10},
                                               "customer_name": "Gold Pickup", "customer_phone": "9000000011"})
    check("KOT & Print opens the order", status == 201 and first.get("table_name") == "Pickup 1", f"{status} {first}")
    check("the KOT can be printed", client.get(first["print_url"]).status_code == 200 and b"Pickup 1" in client.get(first["print_url"]).data)
    tiles = board()
    check("Pickup 1 is on the Table View, as KOT sent", tiles.get("Pickup", {}).get("Pickup 1", {}).get("status") == "kot", tiles.get("Pickup"))
    check("Pickup area is listed first", list(tiles)[0] == "Pickup", list(tiles))
    tid = first["table_id"]
    screen = client.get(f"/tables/{tid}").get_data(as_text=True)
    check("the order opens like a table", "Pickup 1" in screen and "Pickup order" in screen and 'id="row-container"' in screen)
    state = client.get(f"/api/tables/{tid}").get_json()["state"]
    check("order remembers pickup, container and customer", state["takeaway"] and state["takeaway"]["type"] == "pickup" and
          state["takeaway"]["container_mode"] == "percent" and state["takeaway"]["customer_phone"] == "9000000011", state["takeaway"])
    status, body = post(f"/api/tables/{tid}/kot", {"items": [{"item_id": b, "quantity": 1, "note": "less spicy"}], "print": True})
    check("more items with a second KOT", status == 200 and len(body["state"]["kots"]) == 2, status)
    status, body = post(f"/api/tables/{tid}/move", {"to_table_id": tid + 100000})
    check("Move is refused for a pickup order", status in (404, 422), status)
    status, body = post(f"/api/tables/{tid}/bill", {"paid": False, "customer_name": "Gold Pickup", "customer_phone": "9000000011"})
    check("Print Bill works", status == 200 and body.get("bill", {}).get("bill_no"), f"{status} {body.get('error')}")
    bill_id = body["bill"]["bill_id"]
    with app.app_context():
        saved = db.fetch_one("SELECT * FROM bill WHERE bill_id = %s", (bill_id,))
        lines = [billing.BillLine(item_id=i["item_id"], name="x", rate=i["rate"], quantity=q, gst_percent=i["item_gst"])
                 for i, q in ((items[0], 2), (items[1], 1))]
        expected = billing.calculate(lines, Decimal("0"), "percent", Decimal("10"))
    check("bill is a Pickup bill", saved["order_placement_type"] == 2, saved["order_placement_type"])
    check("bill has the 10% container charge", not has_container or Decimal(saved["container_charges"]) == expected.container_charges,
          f"{saved.get('container_charges')} vs {expected.container_charges}")
    check("bill total is right", Decimal(saved["total"]) == expected.grand_total, f"{saved['total']} vs {expected.grand_total}")
    check("bill keeps the customer", saved["customer_mb_no"] == "9000000011" and saved["customer_name"] == "Gold Pickup")
    receipt = client.get(f"/bills/{bill_id}").get_data(as_text=True)
    # databases without the container_charges column keep the container charge in the service charge (as quick bills do)
    check("receipt says PICKUP and shows the container charge", "PICKUP" in receipt and
          ("Container charges" if has_container else "Service charge") in receipt)
    check("Table View shows it as Bill printed", board()["Pickup"]["Pickup 1"]["status"] == "printed")
    status, body = post(f"/api/tables/{tid}/settle", {"payment_mode_id": mode})
    check("Settle works", status == 200, f"{status} {body.get('error')}")
    check("after Settle it is gone from the Table View", "Pickup" not in board(), board().get("Pickup"))
    with app.app_context():
        check("settled bill is in Bill Detail", db.fetch_value("SELECT payment_mode_id AS m FROM bill WHERE bill_id = %s", (bill_id,)) == mode)
    check("the closed order shows as empty to a screen still open", client.get(f"/api/tables/{tid}").get_json()["state"]["status"] == "blank")
    check("the closed order cannot be opened again", client.get(f"/tables/{tid}").status_code == 404)
    status, _ = post(f"/api/tables/{tid}/kot", {"items": [{"item_id": a, "quantity": 1}], "print": True})
    check("no items can be added to the closed order", status == 404, status)

    print("Several at once, reuse, delivery")
    _, p1 = post("/api/takeaway/kot", {"order_type": "pickup", "items": [{"item_id": a, "quantity": 1}]})
    _, p2 = post("/api/takeaway/kot", {"order_type": "pickup", "items": [{"item_id": c, "quantity": 1}]})
    _, d1 = post("/api/takeaway/kot", {"order_type": "delivery", "items": [{"item_id": b, "quantity": 3}],
                                       "container": {"enabled": True, "mode": "amount", "value": 20}})
    check("the hidden Pickup 1 is reused", p1.get("table_id") == tid and p1.get("table_name") == "Pickup 1", p1)
    check("a second open pickup becomes Pickup 2", p2.get("table_name") == "Pickup 2", p2)
    check("a delivery becomes Delivery 1", d1.get("table_name") == "Delivery 1", d1)
    tiles = board()
    check("all three are on the Table View", set(tiles.get("Pickup", {})) == {"Pickup 1", "Pickup 2"} and "Delivery 1" in tiles.get("Delivery", {}))
    state = client.get(f"/api/tables/{p1['table_id']}").get_json()["state"]
    check("a reused table starts empty with new settings", len(state["kots"]) == 1 and state["takeaway"]["container_mode"] is None
          and state["takeaway"]["customer_name"] == "", state["takeaway"])
    status, body = post(f"/api/tables/{d1['table_id']}/bill", {"paid": True, "payment_mode_id": mode})
    check("Print Bill already paid closes a delivery at once", status == 200 and "Delivery" not in board(), f"{status} {body.get('error')}")
    with app.app_context():
        d_bill = db.fetch_one("SELECT order_placement_type, total FROM bill WHERE bill_id = %s", (body["bill"]["bill_id"],))
    check("delivery bill is a Delivery bill with the ₹20 container", d_bill["order_placement_type"] == 3 and
          (not has_container or Decimal(str(d_bill["total"])) >= Decimal("20")), d_bill)
    status, _ = post(f"/api/tables/{p2['table_id']}/cancel", {})
    check("Cancel removes the order from the Table View", status == 200 and "Pickup 2" not in board().get("Pickup", {}))
    state = client.get(f"/api/tables/{p1['table_id']}").get_json()["state"]
    status, _ = post(f"/api/tables/{p1['table_id']}/void", {"line_id": state["kots"][0]["lines"][0]["id"]})
    check("removing its last item removes it too", status == 200 and "Pickup" not in board(), board().get("Pickup"))

    print("Tables, quick bills")
    manage = client.get("/tables/manage").get_data(as_text=True)
    check("Manage Tables does not list pickup / delivery", "Pickup 1" not in manage and "Delivery 1" not in manage)
    with app.app_context():
        real = db.fetch_value("SELECT T.serving_table_id AS t FROM serving_table T LEFT JOIN ks_temp_table X USING (serving_table_id) "
                              "WHERE T.company_detail_id = %s AND T.active = 1 AND X.serving_table_id IS NULL LIMIT 1", (company,))
    if real:
        screen = client.get(f"/tables/{real}").get_data(as_text=True)
        check("Move list on a real table has no pickup / delivery", "Pickup 1" not in screen)
        check("a real table has no takeaway settings", client.get(f"/api/tables/{real}").get_json()["state"]["takeaway"] is None)
    status, body = post("/api/bills", {"order_type": "pickup", "items": [{"item_id": a, "quantity": 1}], "payment_mode_id": mode,
                                       "container": {"enabled": True, "mode": "percent", "value": 10}})
    check("Save & Print still saves a final pickup bill directly", status == 201 and "Pickup" not in board(), status)
    print()
    print("ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
