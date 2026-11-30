"""Staff actions of the old Laravel app for bills, table orders, kitchen tickets and the store's procurement,
issuing and consumption notes (Crud_model and the Admin / CounterManager / StoreManager / Waiter / kitchen
controllers)."""
from __future__ import annotations

from ..utils import now
from . import m_crud, m_dropdown, pdfnote, qb
from .c_customer import app_url
from .c_staff import action, bad_method, each, indexed_errors, inp
from .kernel import json
from .parray import PhpArray, auth_attr
from .php import PhpError, PhpFatal, arith_operand, arr, explode, isset, loose_eq, prop, to_number, to_str
from .phpjson import PhpObject
from .validation import validate

RAW = qb.raw
ADMIN, COUNTER, STORE, WAITER, KITCHEN = ("AdminController", "CounterManagerController", "StoreManagerController",
                                          "WaiterController", "kitchenController")


def _company():
    return auth_attr("company_detail_id")


def _me():
    return auth_attr("aspirant_registration_id")


def _now() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return now().strftime("%Y-%m-%d")


def company_detail() -> list:
    return qb.table("company_detail as M").select(
        "company_detail_id", "company_name_l1", "company_name_l2", "abbreviation", "gst_no",
        RAW("concat('" + app_url() + "','/public/uploads/logo/','" + to_str(_company()) + "','.png') as logo_url")) \
        .where("company_detail_id", _company()).get()


def _abbreviation(data) -> str:
    return to_str(arr(data["company_detail"], 0)["abbreviation"])


def _next_number(prefix: str, query, column: str) -> str:
    """$prefix . str_pad(substr($last->no, 2) + 1, 2, '0', STR_PAD_LEFT), "01" for the first."""
    if query.count() > 0:
        digits = arith_operand(to_str(query.first()[column])[2:], "+") + 1
        return prefix + to_str(digits).rjust(2, "0")
    return prefix + "01"


def _categories(kind: str, folder: str = "/public/uploads/category_img/"):
    """kind: "menu" or "ingredient"."""
    alias = "MC" if kind == "menu" else "IC"
    return qb.table(f"{kind}_category as {alias}").select(
        f"{kind}_category_id", f"{kind}_category_name",
        RAW(f"concat('{app_url()}','{folder}',{kind}_category_id,'.jpg') as {kind}_category_img")) \
        .where(f"{alias}.active", 1).where(f"{alias}.company_detail_id", _company()).get()


def _default_category(kind: str, category, company_first: bool = False):
    if not loose_eq(category, 0):
        return category
    alias = "MC" if kind == "menu" else "IC"
    q = qb.table(f"{kind}_category as {alias}").select(RAW(f"min({kind}_category_id) as min_{kind}_category_id"))
    if company_first:
        q.where(f"{alias}.company_detail_id", _company()).where(f"{alias}.active", 1)
    else:
        q.where(f"{alias}.active", 1).where(f"{alias}.company_detail_id", _company())
    return q.first()[f"min_{kind}_category_id"]


def _menu(category):
    return qb.table("menu as M").join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
        .select("item_id", "item_name", "item_gst", "rate", RAW("1 as quantuty"), "rate as total", "item_description") \
        .where("M.menu_category_id", category).where("MC.company_detail_id", _company()).get()


PRICED = ["ingredient_id", "ingredient_name", "ingredient_gst", "ingredient_unit", RAW("0 as rate"), RAW("1 as quantity"),
          RAW("0 as total"), "ingredient_description"]
PLAIN = ["ingredient_id", "ingredient_name", "ingredient_unit", RAW("1 as quantity")]


def _ingredients(columns, category=None, with_category=True, company=True):
    q = qb.table("ingredient as I") \
        .join("ingredient_category as IC", "I.ingredient_category_id", "=", "IC.ingredient_category_id").select(list(columns))
    if with_category:
        q.where("I.ingredient_category_id", category)
    if company:
        q.where("IC.company_detail_id", _company())
    return q.get()


def _dropdown(name):
    return m_dropdown.get_dropdown(name, "1")


def _payment_options(data, service: bool) -> None:
    data["payment_mode_id_option"] = _dropdown("payment_mode_id")
    if service:
        if len(_dropdown("service_mode_id")) > 0:
            data["service_mode_id_option"] = _dropdown("service_mode_id")
        data["payment_mode_id_default"] = list(data["payment_mode_id_option"].keys())[0]


def _quarter(target: dict) -> None:
    """financial_session / financial_quarter of today, added to the saved row (notes)."""
    month, year = now().month, now().year
    if month < 4:
        target["financial_session"] = year - 1
        target["financial_quarter"] = "Q4"
        return
    target["financial_quarter"] = "Q1" if month < 7 else "Q2" if month < 10 else "Q3"
    target["financial_session"] = str(year)


# ------------------------------------------------------------------------------------------ bills ---

@action("create_bill", ADMIN)
def create_bill_admin(lreq, *_):
    inp(lreq, "controller")
    from ..core import current_app
    base = current_app.config["KS"]["legacy_api"].get("laravel_base_path") or "/var/www/html"
    sep = "\\" if "\\" in base else "/"
    path = sep.join([base.rstrip("/\\"), "app", "Http", "Controllers", "AdminController.php"])
    raise PhpFatal(f"Too few arguments to function App\\Models\\Crud_model::create_bill(), 3 passed in {path} on line "
                   f"{ADMIN_CREATE_BILL_LINE} and exactly 4 expected", "ArgumentCountError")


ADMIN_CREATE_BILL_LINE = 134


@action("create_bill", COUNTER)
def create_bill(lreq, *_):
    table_id, category = inp(lreq, "serving_table_id"), inp(lreq, "menu_category_id")
    data = PhpArray()
    data["company_detail"] = company_detail()
    abbreviation = _abbreviation(data)
    data["menu_category"] = _categories("menu", "/uploads/category_img/")
    category = _default_category("menu", category)
    data["date"] = _now()
    data["menu"] = _menu(category)
    _payment_options(data, True)
    open_bills = qb.table("bill as B").where("payment_mode_id", 0).where("counter_no", _me())
    if not loose_eq(table_id, 0):
        open_bills.where("serving_table_id", table_id).where("active", 2)
    if open_bills.count() > 0:
        rows = qb.table("bill as M").where("payment_mode_id", 0).where("counter_no", _me()).get()
        bill_id = rows[0]["bill_id"]
    else:
        last = qb.table("bill as M").where("company_detail_id", _company()).orderBy("bill_id", "DESC")
        bill_id = qb.table("bill").insertGetId({"bill_no": _next_number(abbreviation, last, "bill_no"),
                                                "company_detail_id": _company(), "counter_no": _me(), "active": 2,
                                                "serving_table_id": table_id})
    data["bill_detail"] = qb.table("bill as M").where("bill_id", bill_id).get()
    return json(data)


@action("update_bill", ADMIN, COUNTER)
def update_bill(lreq, *_):
    bill, details = inp(lreq, "bill"), inp(lreq, "bill_detail")
    if loose_eq(arr(bill, "total_quantity"), 0):
        return json({"error": "chose at list one item"})
    for row in each(details):
        if loose_eq(arr(row, "quantuty"), 0):
            return json({"error": "Quantity could not be Zero"})
    bill = PhpArray(bill)
    month, year = now().month, now().year
    if month < 4:
        bill["financial_session"] = year - 1
        bill["financial_quarter"] = "Q4"
    else:
        bill["financial_quarter"] = "Q1" if month < 7 else "Q2" if month < 10 else "Q3"
    bill["financial_session"] = str(year)
    bill["active"] = 1
    stored = qb.table("bill").where("bill_id", arr(bill, "bill_id")).update(bill)
    for row in each(details):
        line = PhpArray(row)
        line["bill_id"] = bill["bill_id"]
        line["quantity"] = arr(line, "quantuty")
        for key in ("quantuty", "item_description", "total"):
            line.pop(key, None)
        stored = qb.table("bill_detail").insert(dict(line))
    return json({"success": "data updated"} if stored else {"error": "420"})


@action("get_service_charges", COUNTER)
def get_service_charges(lreq, *_):
    service = qb.table("bill_service_mode as SM").where("SM.service_mode_id", inp(lreq, "service_mode_id")).first()
    return json({"service_charges": prop(service, "service_charges"), "service_mode": prop(service, "service_mode")})


@action("orderDetails", COUNTER)
def order_details(lreq, *_):
    return json(m_crud.order_details(inp(lreq, "controller"), inp(lreq, "page"), inp(lreq, "order_id")))


@action("get_table_wise_billing", COUNTER)
def get_table_wise_billing(lreq, *_):
    tables = qb.table("serving_table as ST").where("active", 1).get()
    for row in tables:
        bills = qb.table("bill as B").join("table_order as TO", "TO.bill_id", "=", "B.bill_id") \
            .select("B.bill_id", "B.bill_no", RAW("sum(TO.total) as total")) \
            .where("B.serving_table_id", row["serving_table_id"]).where("B.active", "3").groupBy("B.bill_id")
        total = 0
        if bills.count() > 0:
            for bill in bills.get():
                total = total + to_number(bill["total"])
            row["billing_status"] = 2
            row["total"] = total
            row["table_order"] = bills.get()
        else:
            row["billing_status"] = 1
    return json({"serving_table": tables})


@action("create_table_wise_billing", COUNTER)
def create_table_wise_billing(lreq, *_):
    bill_id, category = inp(lreq, "bill_id"), inp(lreq, "menu_category_id")
    data = PhpArray()
    data["company_detail"] = company_detail()
    _abbreviation(data)
    data["menu_category"] = _categories("menu")
    category = _default_category("menu", category)
    data["date"] = _now()
    data["menu"] = _menu(category)
    _payment_options(data, True)
    data["bill_detail"] = qb.table("bill as M").where("bill_id", bill_id).get()
    data["serving_table"] = qb.table("serving_table as ST").join("bill as B", "B.serving_table_id", "=", "ST.serving_table_id") \
        .where("bill_id", bill_id).where("ST.active", 1).get()
    menu_list = qb.table("table_order as TO").join("table_order_detail as TOD", "TOD.table_order_id", "=", "TO.table_order_id") \
        .join("menu as M", "M.item_id", "=", "TOD.item_id") \
        .select("M.item_id", "M.item_name", "M.item_gst", "M.rate",
                RAW("CAST(sum(TOD.quantity) AS SIGNED INTEGER) as quantuty"), RAW("(sum(TOD.quantity)*M.rate) as total")) \
        .where("TO.bill_id", bill_id).groupBy("TOD.item_id").get()
    if not data["serving_table"]:
        raise PhpFatal('Attempt to assign property "menu_list" on null', "Error")
    data["serving_table"][0]["menu_list"] = menu_list
    return json(data)


# ----------------------------------------------------------------------------------- table orders ---

@action("create_table_order", COUNTER, WAITER)
def create_table_order(lreq, *_):
    table_id, category = inp(lreq, "serving_table_id"), inp(lreq, "menu_category_id")
    data = PhpArray()
    data["company_detail"] = company_detail()
    abbreviation = _abbreviation(data)
    data["menu_category"] = _categories("menu")
    category = _default_category("menu", category)
    data["date"] = _now()
    data["menu"] = _menu(category)

    def open_bill():
        return qb.table("bill as B").where("payment_mode_id", 0).where("counter_no", _me()) \
            .where("serving_table_id", table_id).where("active", 2)
    if open_bill().count() > 0:
        bill_id = open_bill().get()[0]["bill_id"]
    else:
        last = qb.table("bill as M").where("company_detail_id", _company()).orderBy("bill_id", "DESC")
        bill_id = qb.table("bill").insertGetId({"bill_no": _next_number(abbreviation, last, "bill_no"),
                                                "company_detail_id": _company(), "counter_no": _me(),
                                                "serving_table_id": table_id, "active": 2})

    def open_order():
        return qb.table("table_order as M").where("kot_status", 0).where("counter_no", _me()).where("serving_table_id", table_id)
    if open_order().count() > 0:
        order_id = open_order().get()[0]["table_order_id"]
    else:
        last = qb.table("table_order as M").where("company_detail_id", _company()).orderBy("table_order_id", "DESC")
        order_id = qb.table("table_order").insertGetId({
            "table_order_no": _next_number(abbreviation, last, "table_order_no"), "serving_table_id": table_id,
            "company_detail_id": _company(), "counter_no": _me(), "active": 2, "bill_id": to_str(bill_id), "create_bill": 0})
        qb.table("serving_table").where("serving_table_id", table_id).update({"billing_status": 2})
    data["table_order_detail"] = qb.table("table_order as M").where("table_order_id", order_id).get()
    return json(data)


@action("update_table_order", COUNTER, WAITER)
def update_table_order(lreq, *_):
    order, details = inp(lreq, "table_order"), inp(lreq, "table_order_detail")
    if loose_eq(arr(order, "total_quantity"), 0):
        return json({"error": "chose at list one item"})
    for row in each(details):
        if loose_eq(arr(row, "quantuty"), 0):
            return json({"error": "Quantity could not be Zero"})
    order = PhpArray(order)
    order["kot_status"] = 2
    order["active"] = 1
    stored = qb.table("table_order").where("table_order_id", arr(order, "table_order_id")).update(order)
    for row in each(details):
        line = PhpArray(row)
        line["table_order_id"] = order["table_order_id"]
        line["quantity"] = arr(line, "quantuty")
        for key in ("quantuty", "item_description", "item_gst", "total"):
            line.pop(key, None)
        stored = qb.table("table_order_detail").insert(dict(line))
    return json({"success": "data updated"} if stored else {"error": "420"})


@action("get_serving_table", WAITER)
def get_serving_table(lreq, *_):
    tables = qb.table("serving_table as ST").where("active", 1).get()
    for row in tables:
        orders = qb.table("table_order as TO").where("serving_table_id", row["serving_table_id"]).where("create_bill", "0") \
            .where("active", 1)
        total = 0
        if loose_eq(row["billing_status"], 2):
            if orders.count() > 0:
                for order in orders.get():
                    total = total + to_number(order["total"])
            row["total"] = total
            row["table_order"] = orders.get()
    return json({"serving_table": tables})


@action("close_table_order", WAITER)
def close_table_order(lreq, *_):
    table_id = inp(lreq, "serving_table_id")
    data = PhpArray()
    data["serving_table"] = qb.table("serving_table as ST").where("serving_table_id", table_id).where("active", 1).get()
    qb.table("serving_table as ST").where("company_detail_id", _company()).where("serving_table_id", table_id) \
        .where("active", 1).update({"billing_status": 1})
    qb.table("table_order as TO").where("counter_no", _me()).where("total_quantity", ">", "0") \
        .where("serving_table_id", table_id).where("create_bill", 0).update({"create_bill": 1})
    qb.table("bill as B").where("counter_no", _me()).where("serving_table_id", table_id).where("active", 2) \
        .update({"active": 3})

    def lines():
        return qb.table("table_order as TO").join("table_order_detail as TOD", "TOD.table_order_id", "=", "TO.table_order_id") \
            .join("menu as M", "M.item_id", "=", "TOD.item_id")

    def closed(q):
        return q.where("TO.serving_table_id", table_id).where("TO.bill_id", "0").where("TO.active", 1)
    data["bill"] = closed(lines().select(
        RAW("sum(TOD.quantity) as total_quantity"), RAW("round(sum(TOD.quantity*M.rate),2) as total"),
        RAW("round(sum(TOD.quantity*M.rate*M.item_gst/200),2) as cgst"),
        RAW("round(sum(TOD.quantity*M.rate*M.item_gst/200),2) as sgst"), RAW("DATE_FORMAT(now(),'%Y-%m-%d') as billing_date"),
        RAW("'" + to_str(_company()) + "' as company_detail_id"), RAW("'1' as active"))).groupBy("TO.serving_table_id").get()
    data["bill_detail"] = closed(lines().select("M.item_id", "M.item_name", "M.item_gst", "M.rate",
                                                RAW("sum(TOD.quantity) as quantity"))).groupBy("TOD.item_id").get()
    return data


# ---------------------------------------------------------------------------------------- kitchen ---

@action("kitchen_order_ticket_current", KITCHEN)
def kitchen_order_ticket_current(lreq, *_):
    raise bad_method("Call to undefined method App\\Models\\Crud_model::kitchen_order_ticket_current()")


@action("download_pdf", KITCHEN)
def download_pdf(lreq, *_):
    # the model's JsonResponse is wrapped in response()->json() again
    return json({"headers": PhpObject(), "original": m_crud.download_pdf(inp(lreq, "controller"), inp(lreq, "page"),
                                                                         inp(lreq, "id")), "exception": None})


@action("get_kot", KITCHEN)
def get_kot(lreq, *_):
    rows = qb.table("table_order as TO").join("table_order_detail as TOD", "TOD.table_order_id", "=", "TO.table_order_id") \
        .join("serving_table as ST", "ST.serving_table_id", "=", "TO.serving_table_id") \
        .join("bill as B", "B.bill_id", "=", "TO.bill_id") \
        .select([RAW("'' as abc_index"), "TO.table_order_id", "TO.table_order_no", "TO.total_quantity", "TO.ordering_date",
                 "TO.total", "TO.kot_status", "ST.serving_table_name",
                 RAW("group_concat(concat(TOD.item_name,'**',TOD.quantity) separator'|') as item_detail"), "B.bill_no",
                 RAW("'' as download")]) \
        .where("TO.create_bill", 0).groupBy("TO.table_order_id").orderBy("TO.serving_table_id") \
        .orderBy("ordering_date", "DESC").orderBy("B.bill_no", "ASC").orderBy("table_order_no", "DESC").get()
    for row in rows:
        row["item_detail"] = explode("|", row["item_detail"])
    return json({"table_header": ["S.No.", "Code", "UNI Id", "Name", "Contact NO", "Institute", "University",
                                  "Payment Status", "Attendance Sign", "Certificate No", "Receiving Sign"],
                 "table_data": rows})


# ------------------------------------------------------------------------------ procurement notes ---

def _open_note(table: str, alias: str, key: str, ref: str, abbreviation: str, company_in_open: bool, company_in_last: bool,
               company_in_insert: bool, company_in_fetch: bool | None = None):
    """The user's unfinished note, or a new one with the next number."""
    def unfinished(with_company):
        if company_in_open and table == "procurement_note" and with_company:
            return qb.table(f"{table} as {alias}").where("active", 2).where(f"{alias}.company_detail_id", _company()) \
                .where("counter_no", _me())
        q = qb.table(f"{table} as {alias}").where("active", 2).where("counter_no", _me())
        if with_company:
            q.where(f"{alias}.company_detail_id", _company())
        return q
    if unfinished(company_in_open).count() > 0:
        fetch_company = company_in_open if company_in_fetch is None else company_in_fetch
        return unfinished(fetch_company).get()[0][key]
    last = qb.table(f"{table} as {alias}")
    if company_in_last:
        last.where(f"{alias}.company_detail_id", _company())
    last.orderBy(key, "DESC")
    values = {ref: _next_number(abbreviation, last, ref), "counter_no": _me()}
    if company_in_insert:
        values["company_detail_id"] = _company()
    values["active"] = 2
    return qb.table(table).insertGetId(values)


@action("create_procurement_note", ADMIN, STORE)
def create_procurement_note(lreq, *_):
    data = PhpArray()
    data["company_detail"] = company_detail()
    abbreviation = _abbreviation(data)
    data["ingredient_category"] = _categories("ingredient")
    category = _default_category("ingredient", inp(lreq, "ingredient_category_id"))
    data["date"] = _now()
    data["procurement_date"] = _today()
    data["ingredient"] = _ingredients(PRICED, category)
    data["vendor_id_option"] = _dropdown("vendor_id")
    data["payment_mode_id_option"] = _dropdown("payment_mode_id")
    note_id = _open_note("procurement_note", "PN", "procurement_note_id", "procurement_ref_no", abbreviation,
                         False, False, False)
    data["procurement_note_detail"] = qb.table("procurement_note as PN").where("procurement_note_id", note_id).get()
    return json(data)


@action("create_procurement_note_search", ADMIN, STORE)
def create_procurement_note_search(lreq, *_):
    data = PhpArray()
    data["company_detail"] = company_detail()
    abbreviation = _abbreviation(data)
    data["date"] = _now()
    data["procurement_date"] = _today()
    data["ingredient"] = _ingredients(PRICED, with_category=False)
    data["vendor_id_option"] = _dropdown("vendor_id")
    data["payment_mode_id_option"] = _dropdown("payment_mode_id")
    note_id = _open_note("procurement_note", "PN", "procurement_note_id", "procurement_ref_no", abbreviation,
                         True, False, True, company_in_fetch=False)
    data["procurement_note_detail"] = qb.table("procurement_note as PN").where("procurement_note_id", note_id).get()
    return json(data)


@action("ingredient_search", ADMIN, STORE)
def ingredient_search(lreq, *_):
    return json(qb.table("ingredient as I")
                .join("ingredient_category as IC", "I.ingredient_category_id", "=", "IC.ingredient_category_id")
                .select(list(PRICED)).where("ingredient_name", "LIKE", "%" + to_str(inp(lreq, "ing_search")) + "%")
                .where("IC.company_detail_id", _company()).get())


def _vendor_status(vendor_id) -> int:
    company_state = prop(qb.table("company_detail as CD").first(), "state")
    vendor_state = prop(qb.table("vendor as V").where("vendor_id", vendor_id).where("V.company_detail_id", _company()).first(),
                        "vendor_state")
    return 1 if loose_eq(vendor_state, company_state) else 0


@action("vendor_status", ADMIN)
def vendor_status(lreq, *_):
    return json({"vendor_status": _vendor_status(inp(lreq, "vendor_id"))})


PROCUREMENT_LIST = ("group_concat(concat({id}I.ingredient_name,'***',PND.quantity,'***',PND.ingredient_unit,'***',PND.rate,"
                    "'***',PND.ingredient_gst,'***',PND.total) separator'|') as ingredient_list")


def _split_list(row, keys) -> None:
    """ "1***Flour***2***KG|..." -> [{ingredient_id, ...}, ...]"""
    out = []
    for text in explode("|", row["ingredient_list"]):
        parts = explode("***", text)
        item = {}
        for i, key in enumerate(keys):
            value = arr(parts, i)
            item[key] = _to_int(value) if i == 0 else value
        out.append(item)
    row["ingredient_list"] = out


def _to_int(text) -> int:
    import re
    m = re.match(r"\s*[+-]?\d+", to_str(text))
    return int(m.group(0)) if m else 0


def _procurement_for_edit(data, note_id) -> None:
    qb.statement("SET SESSION group_concat_max_len = 1000000;")
    rows = qb.table("procurement_note as PN") \
        .join("procurement_note_detail as PND", "PND.procurement_note_id", "=", "PN.procurement_note_id") \
        .join("ingredient as I", "I.ingredient_id", "=", "PND.ingredient_id") \
        .select(["PN.procurement_note_id as abc_index", "PN.procurement_ref_no", "PN.invoice_no", "PN.procurement_date",
                 "PN.total_quantity", "PN.total", "PN.cgst", "PN.sgst", "PN.vendor_id",
                 RAW(PROCUREMENT_LIST.replace("{id}", "I.ingredient_id,'***',")),
                 RAW("if(payment_status=1,'Paid','In Process') as payment_status")]) \
        .where("PN.procurement_note_id", note_id).where("PN.company_detail_id", _company()) \
        .groupBy("PN.procurement_note_id").get()
    row = arr(rows, 0)
    data["venor_status"] = _vendor_status(row["vendor_id"])
    _split_list(row, ("ingredient_id", "ingredient_name", "quantity", "ingredient_unit", "rate", "ingredient_gst", "total"))
    data["procurement_note_detail"] = rows


@action("edit_procurement_note", ADMIN, STORE)
def edit_procurement_note(lreq, *_):
    note_id = arr(explode("_", inp(lreq, "procurement_note_id")), 1)
    data = PhpArray()
    data["company_detail"] = company_detail()
    _abbreviation(data)
    data["ingredient_category"] = _categories("ingredient")
    category = _default_category("ingredient", inp(lreq, "ingredient_category_id"))
    data["date"] = _now()
    data["ingredient"] = _ingredients(PRICED, category)
    data["vendor_id_option"] = _dropdown("vendor_id")
    data["payment_mode_id_option"] = _dropdown("payment_mode_id")
    if not loose_eq(note_id, 0):
        _procurement_for_edit(data, note_id)
    else:
        data["error"] = "Not a valid procurement_note_id"
    return json(data)


@action("edit_procurement_note_search", ADMIN, STORE)
def edit_procurement_note_search(lreq, *_):
    note_id = arr(explode("_", inp(lreq, "procurement_note_id")), 1)
    data = PhpArray()
    data["date"] = _now()
    data["ingredient"] = _ingredients(PRICED, with_category=False)
    data["vendor_id_option"] = _dropdown("vendor_id")
    data["payment_mode_id_option"] = _dropdown("payment_mode_id")
    data["company_detail"] = company_detail()
    if not loose_eq(note_id, 0):
        _procurement_for_edit(data, note_id)
    else:
        data["error"] = "Not a valid procurement_note_id"
    return json(data)


def _update_procurement(lreq, with_igst: bool):
    note, details, page = inp(lreq, "procurement_note"), inp(lreq, "procurement_note_detail"), inp(lreq, "page")
    if loose_eq(arr(note, "total_quantity"), 0):
        return json({"error": "chose at list one item"})
    if not isset(note, "procurement_date") or loose_eq(note["procurement_date"], ""):
        return json({"error": "Enter Procurement Date"})
    if not isset(note, "invoice_no") or loose_eq(note["invoice_no"], ""):
        return json({"error": "Enter Invoice Number"})
    if loose_eq(arr(note, "vendor_id"), ""):
        return json({"error": "Select Vendor"})
    note = PhpArray(note)
    _quarter(note)
    note["active"] = 1
    note_id = arr(note, "procurement_note_id")
    stored = qb.table("procurement_note").where("procurement_note_id", note_id).update(note)
    if loose_eq(page, "edit_procurement"):
        qb.table("procurement_note_detail").where("procurement_note_id", note_id).delete()
    for row in each(details):
        line = PhpArray(row)
        line["procurement_note_id"] = note_id
        line["quantity"] = arr(line, "quantity")
        line.pop("item_description", None)
        stored = qb.table("procurement_note_detail").insert(dict(line))
    if not stored:
        return json({"error": "420"})
    qb.statement("SET SESSION group_concat_max_len = 1000000;")
    columns = ["PN.procurement_note_id as abc_index", "PN.procurement_ref_no", "PN.procurement_date", "PN.total_quantity",
               "PN.total", "PN.cgst", "PN.sgst"] + (["PN.igst"] if with_igst else []) + \
              ["PN.vendor_id", RAW(PROCUREMENT_LIST.replace("{id}", "")),
               RAW("if(payment_status=1,'Paid','In Process') as payment_status")]
    saved = qb.table("procurement_note as PN") \
        .join("procurement_note_detail as PND", "PND.procurement_note_id", "=", "PN.procurement_note_id") \
        .join("ingredient as I", "I.ingredient_id", "=", "PND.ingredient_id").select(columns) \
        .where("PN.procurement_note_id", note_id).groupBy("PN.procurement_note_id").first()
    items = explode("|", prop(saved, "ingredient_list"))
    saved["ingredient_list"] = items
    company = qb.table("company_detail as M").get()
    vendor = qb.table("vendor as V").where("vendor_id", saved["vendor_id"]).get()
    pdfnote.save_note("procurement", note_id, saved, company, vendor)
    return json({"success": "data updated"})


@action("update_procurement_note", ADMIN)
def update_procurement_note_admin(lreq, *_):
    return _update_procurement(lreq, True)


@action("update_procurement_note", STORE)
def update_procurement_note_store(lreq, *_):
    return _update_procurement(lreq, False)


# --------------------------------------------------------------------- issuing, consumption notes ---

@action("create_issuing_note", ADMIN, COUNTER)
def create_issuing_note(lreq, *_):
    data = PhpArray()
    data["company_detail"] = company_detail()
    abbreviation = _abbreviation(data)
    data["ingredient_category"] = _categories("ingredient")
    category = _default_category("ingredient", inp(lreq, "ingredient_category_id"))
    data["date"] = _now()
    data["ingredient"] = _ingredients(PLAIN + ["ingredient_description"], category)
    data["vendor_id_option"] = _dropdown("vendor_id")
    note_id = _open_note("issuing_note", "IN", "issuing_note_id", "issuing_ref_no", abbreviation, True, True, True)
    data["issuing_note_detail"] = qb.table("issuing_note as PN").where("issuing_note_id", note_id).get()
    return json(data)


@action("create_consumption_note", ADMIN, COUNTER)
def create_consumption_note(lreq, *_):
    data = PhpArray()
    data["ingredient_category"] = _categories("ingredient")
    category = _default_category("ingredient", inp(lreq, "ingredient_category_id"))
    data["date"] = _now()
    data["ingredient"] = _ingredients(PLAIN + ["ingredient_description"], category)
    data["vendor_id_option"] = _dropdown("vendor_id")
    data["payment_mode_id_option"] = _dropdown("payment_mode_id")
    note_id = _open_note("consumption_note", "PN", "consumption_note_id", "consumption_ref_no", "SS", False, False, True)
    data["company_detail"] = company_detail()
    data["consumption_note_detail"] = qb.table("consumption_note as PN").where("consumption_note_id", note_id).get()
    return json(data)


def _edit_note(lreq, kind: str, category, company_filter: bool):
    note_id = arr(explode("_", inp(lreq, f"{kind}_note_id")), 1)
    key = f"{kind}_note_id"
    data = PhpArray()
    data["ingredient_category"] = _categories("ingredient")
    category = _default_category("ingredient", category, company_first=kind == "consumption")
    data["date"] = _now()
    data["ingredient"] = _ingredients(PLAIN, category)
    data["payment_mode_id_option"] = _dropdown("payment_mode_id")
    data["company_detail"] = company_detail()
    if loose_eq(note_id, 0):
        data["error"] = f"Not a valid {key}"
        return json(data)
    if kind == "issuing":
        qb.statement("SET SESSION group_concat_max_len = 1000000;")
    q = qb.table(f"{kind}_note as IN").join(f"{kind}_note_detail as IND", f"IND.{key}", "=", f"IN.{key}") \
        .join("ingredient as I", "I.ingredient_id", "=", "IND.ingredient_id") \
        .select([f"IN.{key} as abc_index", f"IN.{kind}_ref_no", f"IN.{kind}_date", "IN.total_quantity",
                 RAW("group_concat(concat(I.ingredient_id,'***',I.ingredient_name,'***',IND.quantity,'***',"
                     "IND.ingredient_unit,'***') separator'|') as ingredient_list")]).where(f"IN.{key}", note_id)
    if company_filter:
        q.where("IN.company_detail_id", _company())
    rows = q.groupBy(f"IN.{key}").get()
    _split_list(arr(rows, 0), ("ingredient_id", "ingredient_name", "quantity", "ingredient_unit"))
    data[f"{kind}_note_detail"] = rows
    return json(data)


@action("edit_issuing_note", ADMIN, COUNTER)
def edit_issuing_note(lreq, *_):
    return _edit_note(lreq, "issuing", inp(lreq, "ingredient_category_id"), True)


@action("edit_consumption_note", ADMIN, COUNTER)
def edit_consumption_note(lreq, *_):
    return _edit_note(lreq, "consumption", inp(lreq, "ingredient_category_id"), False)


def _update_note(lreq, kind: str):
    note, details, page = inp(lreq, f"{kind}_note"), inp(lreq, f"{kind}_note_detail"), inp(lreq, "page")
    key = f"{kind}_note_id"
    if loose_eq(arr(note, "total_quantity"), 0):
        return json({"error": "chose at list one item"})
    if not isset(note, f"{kind}_date") or loose_eq(note[f"{kind}_date"], ""):
        return json({"error": f"Enter {kind.capitalize()} Date"})
    note = PhpArray(note)
    _quarter(note)
    for row in each(details):
        arr(note, key)
        if loose_eq(arr(row, "quantity"), 0):
            return json({"error": "Quantity could not be Zero"})
    note["active"] = 1
    note_id = arr(note, key)
    stored = qb.table(f"{kind}_note").where(key, note_id).update(note)
    if loose_eq(page, f"edit_{kind}"):
        qb.table(f"{kind}_note_detail").where(key, note_id).delete()
    for row in each(details):
        line = PhpArray(row)
        line[key] = note_id
        line["quantity"] = arr(line, "quantity")
        for unused in ("quantuty", "item_description", "total"):
            line.pop(unused, None)
        stored = qb.table(f"{kind}_note_detail").insert(dict(line))
    if not stored:
        return json({"error": "420"})
    saved = qb.table(f"{kind}_note as IN").join(f"{kind}_note_detail as IND", f"IND.{key}", "=", f"IN.{key}") \
        .join("ingredient as I", "I.ingredient_id", "=", "IND.ingredient_id") \
        .select([f"IN.{key} as abc_index", f"IN.{kind}_ref_no", f"IN.{kind}_date", "IN.total_quantity",
                 RAW("group_concat(concat(I.ingredient_name,'***',IND.quantity,'***',IND.ingredient_unit) separator'|') "
                     "as ingredient_list"),
                 RAW(f"if({kind}_note_status=1,'Issued','Not Issued') as {kind}_note_status")]) \
        .where(f"IN.{key}", note_id).groupBy(f"IN.{key}").first()
    items = explode("|", prop(saved, "ingredient_list"))
    saved["ingredient_list"] = items
    pdfnote.save_note(kind, note_id, saved, qb.table("company_detail as M").get())
    return json({"success": "data updated"})


@action("update_issuing_note", ADMIN, COUNTER)
def update_issuing_note(lreq, *_):
    return _update_note(lreq, "issuing")


@action("update_consumption_note", ADMIN, COUNTER)
def update_consumption_note(lreq, *_):
    return _update_note(lreq, "consumption")


# ---------------------------------------------------------------------------- consumption formula ---

@action("create_consumption_formula", ADMIN)
def create_consumption_formula(lreq, *_):
    data = PhpArray()
    data["date"] = _now()
    data["consumption_date"] = _today()
    data["ingredient"] = _ingredients(PLAIN, with_category=False, company=False)
    data["item_id_option"] = _dropdown("item_id")
    data["company_detail"] = company_detail()
    return json(data)


@action("edit_consumption_formula", ADMIN)
def edit_consumption_formula(lreq, *_):
    item_id = arr(explode("_", inp(lreq, "item_id")), 1)
    data = PhpArray()
    data["date"] = _now()
    data["consumption_date"] = _today()
    data["ingredient"] = _ingredients(PLAIN, with_category=False, company=False)
    data["company_detail"] = company_detail()
    items = qb.table("menu as M").where("M.item_id", item_id).get()
    data["item"] = items[0] if items else None
    if loose_eq(item_id, 0):
        data["error"] = "Not a valid procurement_note_id"
        return json(data)
    qb.statement("SET SESSION group_concat_max_len = 1000000;")
    rows = qb.table("menu as M").leftJoin("consumption_formula as CF", "CF.item_id", "=", "M.item_id") \
        .leftJoin("ingredient as I", "I.ingredient_id", "=", "CF.ingredient_id") \
        .select(["M.item_id as abc_index",
                 RAW("group_concat(concat(I.ingredient_id,'***',I.ingredient_name,'***',CF.quantity,'***',CF.ingredient_unit) "
                     "separator'|') as ingredient_list"), RAW("sum(CF.quantity) as total_quantity")]) \
        .where("M.item_id", item_id).groupBy("M.item_id").get()
    row = arr(rows, 0)
    if not loose_eq(row["ingredient_list"], None) and not loose_eq(row["ingredient_list"], ""):
        _split_list(row, ("ingredient_id", "ingredient_name", "quantity", "ingredient_unit"))
        data["consumption_formula_data"] = rows
    else:
        data["consumption_formula_data"] = ""
    return json(data)


@action("update_consumption_formula", ADMIN)
def update_consumption_formula(lreq, *_):
    formula, details = inp(lreq, "consumption_formula"), inp(lreq, "consumption_formula_detail")
    if loose_eq(arr(formula, "total_quantity"), 0):
        return json({"error": "chose at list one item"})
    item_id = arr(formula, "item_id")
    qb.table("consumption_formula").where("item_id", item_id).delete()
    stored = None
    for row in each(details):
        line = PhpArray(row)
        line["item_id"] = item_id
        for key in ("ingredient_gst", "rate", "total", "ingredient_description"):
            line.pop(key, None)
        stored = qb.table("consumption_formula").insert(dict(line))
    if stored is None:
        raise PhpError("Undefined variable $stored")
    return json({"success": "data updated"} if stored else {"error": "420"})


# ------------------------------------------------------------------------------ employee: modules ---

def module_field(module_id):
    """Admin::module_field()"""
    if loose_eq(module_id, "edit"):
        raise PhpError("Undefined variable $page")
    rows = qb.table("admission_module_section as MS") \
        .join("admission_module_sub_section as MSS", "MS.module_section_id", "=", "MSS.module_section_id") \
        .join("admission_module_field as MF", "MSS.module_sub_section_id", "=", "MF.module_sub_section_id") \
        .where("MS.module_id", module_id) \
        .select("MF.module_field_id", "MF.module_field_name as field_id", "MF.module_field_type as type",
                "MF.module_field_validation as validation", "MF.order as order").orderBy("MF.order").get()
    for row in rows:
        row["value"] = ""
        if row["type"] in ("select", "check_box_list", "multiple"):
            row["option"] = m_dropdown.get_dropdown(row["field_id"], "", "", "")
        row["error"] = ""
    if not rows:
        raise PhpError("Undefined variable $form_field")
    return rows


@action("store_module_data", "AspirantController")
def store_module_data(lreq, param1="", param2="", *_):
    if loose_eq(param2, ""):
        raise PhpError("Undefined variable $field1")
    field1 = module_field(param2)
    form = m_crud.get_form_data(lreq, "add", "0", field1)
    v = validate(form["table_field"], form["attr_rule_check"])
    if v.fails():
        return json(indexed_errors(v, field1))
    return None


