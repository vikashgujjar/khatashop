"""App\\Models\\Crud_model of the old Laravel app: the generic list / form / save / delete code behind
every staff page. Each page branch is kept as written in PHP (columns, joins, filters, the order of the
selected columns), so the answers and error messages stay the same."""
from __future__ import annotations

import math
import random
from datetime import datetime

from ..utils import now
from . import kernel, qb
from .parray import PhpArray, auth_attr, current_request
from .php import (PhpError, PhpFatal, arith_operand, arr, coalesce, empty, explode, isset, json_decode, loose_eq,
                  prop, strtolower, to_str)

RAW = qb.raw


def app_url() -> str:
    from .c_customer import app_url as base
    return base()


def _view_order_flag() -> int:
    return 1 if strtolower(auth_attr("view_order")) == "true" else 0


# ------------------------------------------------------------------------- pagination_search ---

def pagination_search(query, columns, column_search, page_index, page_size, sort_id, sort_status, search):
    if not loose_eq(search, None):
        if isinstance(search, (list, dict)):
            raise PhpError("Array to string conversion")

        def any_column(q):
            for column in (column_search or {}).values():
                if not loose_eq(column, "index"):
                    q.orWhere(column, "LIKE", "%" + to_str(search) + "%")
        query.where(any_column)
    result = PhpArray()
    result["pageIndex"] = page_index
    result["columns"] = list(columns.keys())
    result["columns_id"] = list(columns.values())
    result["length"] = len(query.get())
    result["pageSize"] = page_size
    size = arith_operand(page_size, "/", "int", left=False)
    if size == 0:
        raise PhpFatal("Division by zero", "DivisionByZeroError")
    result["page_count"] = float(math.ceil(result["length"] / size))
    if loose_eq(page_index, result["page_count"]):
        result["data_per_page"] = result["length"] % int(size)
    else:
        result["data_per_page"] = page_size
    index = arith_operand(page_index, "-", "int")
    result["data"] = query.limit(int(size)).offset(int(size * (index - 1))).get()
    result["status"] = _view_order_flag()
    return result


# ---------------------------------------------------------------------------- get_table_data ---

ORDER_PAYMENT_CASE = ("\n            CASE \n            WHEN payment_status = 1 THEN 'Paid'\n            WHEN payment_status = 2 THEN 'Pending'\n"
                      "            WHEN payment_status = 3 THEN 'Cancelled'\n            WHEN payment_status = 0 THEN 'Failed'\n"
                      "            ELSE 'Unknown'\n            END as payment_status\n            ")
ORDER_STATUS = "JSON_UNQUOTE(JSON_EXTRACT(O.status, '$[0].status')) as status"
ORDERS_ITEMS = ("\n    GROUP_CONCAT(\n        CONCAT(OI.item_name, ' (Qty: ', OI.quantity, ', Rate: ', OI.rate, ')')\n"
                "        ORDER BY OI.item_id ASC \n        SEPARATOR '\n'\n    ) as items\n")
ORDERS_HOURS = ("\n    TIMESTAMPDIFF(\n        HOUR,\n        STR_TO_DATE(\n            JSON_UNQUOTE(JSON_EXTRACT(O.notes, CONCAT('$[', "
                "JSON_SEARCH(O.notes,'one','Order Created', NULL, '$[*].value'), '].time'))),\n            '%b %d, %Y %h:%i %p'\n"
                "        ),\n        STR_TO_DATE(\n            JSON_UNQUOTE(JSON_EXTRACT(O.notes, CONCAT('$[', JSON_SEARCH(O.notes,"
                "'one','Order delivered', NULL, '$[*].value'), '].time'))),\n            '%b %d, %Y %h:%i %p'\n        )\n"
                "    ) as delivery_duration_hours\n")
_TS_PART = ("        STR_TO_DATE(\n            JSON_UNQUOTE(\n                JSON_EXTRACT(\n                    O.notes,\n"
            "                    CONCAT(\n                        '$[',\n                        REPLACE(\n"
            "                            JSON_SEARCH(O.notes, 'one', '{label}', NULL, '$[*].value'),\n"
            "                            '$[',\n                            ''\n                        ),\n"
            "                        '].time'\n                    )\n                )\n            ),\n"
            "            '%b %d, %Y %h:%i %p'\n        )")
ORDERS_DELIVERY = ("\n\n    TIMESTAMPDIFF(\n        MINUTE,\n\n        -- ORDER CREATED TIME\n" + _TS_PART.replace("{label}", "Order Created")
                   + ",\n\n        -- ORDER DELIVERED TIME\n" + _TS_PART.replace("{label}", "Order delivered")
                   + "\n    ) AS delivery_time\n\n")
DELIVERED_ITEMS = ("\n            GROUP_CONCAT(\n            CONCAT(OI.item_name, ' (Qty: ', OI.quantity, ', Rate: ', OI.rate, ')')\n"
                   "            ORDER BY OI.item_id ASC \n            SEPARATOR '\n'\n            ) as items\n            ")
COMMENT_CARD_FIELDS = [
    RAW("if(choice_of_menu=1,'NILL',if(choice_of_menu=4,'EXCELLENT',if(choice_of_menu=3,'GOOD','FAIR'))) as choice_of_menu"),
    RAW("if(food_quality=1,'NILL',if(food_quality=4,'EXCELLENT',if(food_quality=3,'GOOD','FAIR'))) as food_quality"),
    RAW("if(service=1,'NILL',if(service=4,'EXCELLENT',if(service=3,'GOOD','FAIR'))) as service"),
    RAW("if(courtesys=1,'NILL',if(courtesys=4,'EXCELLENT',if(courtesys=3,'GOOD','FAIR'))) as courtesys"),
    RAW("if(atmosphere=1,'NILL',if(atmosphere=4,'EXCELLENT',if(atmosphere=3,'GOOD','FAIR'))) as atmosphere"),
    RAW("if(decor=1,'NILL',if(decor=4,'EXCELLENT',if(decor=3,'GOOD','FAIR'))) as decor"),
    RAW("if(cleanliness=1,'NILL',if(ambience=4,'EXCELLENT',if(ambience=3,'GOOD','FAIR'))) as ambience"),
    RAW("if(cleanliness=1,'NILL',if(cleanliness=4,'EXCELLENT',if(cleanliness=3,'GOOD','FAIR'))) as cleanliness"),
    RAW("if(update_on_events_and_promotion=0,'NO','YES') as update_on_events_and_promotion"),
    RAW("if(billboard=0,'NO','YES') as billboard"),
    RAW("if(word_of_mouth=0,'NO','YES') as word_of_mouth"),
    RAW("if(newspaper=0,'NO','YES') as newspaper"),
    RAW("if(by_email=0,'NO','YES') as by_email"),
    RAW("if(local_recommendation=0,'NO','YES') as local_recommendation"),
    RAW("if(general_appearance=0,'NO','YES') as general_appearance"),
    "Other",
    "website",
    RAW("if(room=0,'NO','YES') as room"),
    RAW("if(sugar_n_spice=0,'NO','YES') as sugar_n_spice"),
    RAW("if(zafran=0,'NO','YES') as zafran"),
    RAW("if(spa_health_club=0,'NO','YES') as spa_health_club"),
    RAW("if(lounge=0,'NO','YES') as lounge"),
    RAW("if(mm_banquet_hall=0,'NO','YES') as mm_banquet_hall"),
    RAW("if(star=0,'NO','YES') as star"),
    RAW("if(sensation=0,'NO','YES') as sensation"),
    RAW("if(dream=0,'NO','YES') as dream"),
    RAW("if(swimming_pool=0,'NO','YES') as swimming_pool"),
]
ORDER_DETAIL_COLUMNS = [
    "o.order_id as abc_index", "ca.name as customer_name", "c.customer_mobile_no as  mobile",
    RAW("CASE o.isReady WHEN '1' THEN 'Ready' WHEN '0' THEN 'Not Ready' ELSE 'Unknown' END as isReady"),
    RAW("CASE o.is_confirmed WHEN '1' THEN 'Confirmed' WHEN '0' THEN 'Not Confirmed' ELSE 'Unknown' END as is_confirmed"),
    "ca.customer_address as address", RAW("CONCAT(d.first_name, ' ', d.last_name) as driver_name"), "o.driver_id",
    "o.total", "o.discount", "o.delivery_charge", "o.status", "o.tax", "o.grand_total", "o.created_at",
    "o.delivered_by_driver", "o.payment_status", "pr.orderId", "o.notes",
]
NOTE_LIST = ("group_concat(concat('<b>',I.ingredient_name,' </b>[QNTY ',{a}.quantity,' ',{a}.ingredient_unit,']') "
             "separator'<br>') as ingredient_list")


def _sel(fld: PhpArray) -> list:
    return list(fld.values())


def _company():
    return auth_attr("company_detail_id")


def _orders_filters(query, sort, date_column="O.created_at"):
    if not empty(sort):
        if isset(sort, "month") and not loose_eq(sort["month"], "0"):
            query.whereMonth("B.created_at", sort["month"]).orderBy(RAW("MONTH(B.created_at)"), "ASC")
        if isset(sort, "payment_status1") and not loose_eq(sort["payment_status1"], ""):
            query.where("O.payment_status", sort["payment_status1"])
        if not empty(coalesce(sort, "start_date")) and not empty(coalesce(sort, "end_date")):
            query.whereBetween(RAW(f"DATE({date_column})"), [sort["start_date"], sort["end_date"]])
        if isset(sort, "status_order") and not loose_eq(sort["status_order"], "0"):
            query.whereRaw("JSON_UNQUOTE(JSON_EXTRACT(O.status, '$[0].status')) = ?", [sort["status_order"]])


def _attach_order_extras(rows):
    """order_detail / order_detail1: status text, delivery time, items."""
    for order in rows:
        status = json_decode(order["status"], True)
        if not empty(status) and isset(status, 0, "status"):
            order["status"] = status[0]["status"]
        else:
            order["status"] = "Unknown"
        notes = json_decode(order["notes"], True)
        created = delivered = None
        if notes is not None and _count(notes) > 1:
            for row in (notes.values() if isinstance(notes, dict) else notes):
                value = strtolower(arr(row, "value")).strip(" \t\n\r\0\x0B")
                if value == "order created":
                    created = arr(row, "time")
                if value == "order delivered":
                    delivered = arr(row, "time")
        if not empty(created) and not empty(delivered):
            start, end = _php_datetime(created), _php_datetime(delivered)
            diff = abs(end - start)
            hours = (diff.seconds // 3600)
            minutes = (diff.seconds % 3600) // 60
            order["delivered_time1"] = f"{hours} hours {minutes} minutes"
        order["delivered_time"] = delivered
        order["items"] = qb.table("order_items").where("order_id", order["abc_index"]) \
            .select("item_name", "quantity", "rate", "item_gst", "total").get()
    return rows


def _count(value) -> int:
    if isinstance(value, (list, dict)):
        return len(value)
    from .php import type_name
    raise PhpFatal(f"count(): Argument #1 ($value) must be of type Countable|array, {type_name(value)} given", "TypeError")


def _php_datetime(text) -> datetime:
    """new DateTime($text) for the formats the app writes ("Nov 21, 2026 10:00 AM", ISO)."""
    raw_text = to_str(text).strip()
    for fmt in ("%b %d, %Y %I:%M %p", "%b %d, %Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M",
                "%Y-%m-%d", "%d-%m-%Y %H:%M:%S", "%B %d, %Y %I:%M %p"):
        try:
            return datetime.strptime(raw_text, fmt)
        except ValueError:
            continue
    raise PhpFatal(f'Failed to parse time string ({raw_text}) at position 0 ({raw_text[:1]}): The timezone could not be '
                   "found in the database", "DateMalformedStringException")


def get_table_data(page, sort, page_index=0, page_size=10, sort_id=None, sort_status=None, search=None):
    base_url = app_url()
    clm = qb.table("function_field").select("data", "name", "field_id", "search_column").where("data", "!=", "NA") \
        .where("function", page).orderBy("order").get()
    columns = column_search = None
    fld = PhpArray()
    for row in clm:
        columns = columns if columns is not None else PhpArray()
        columns[row["name"]] = row["data"]
        if loose_eq(row["search_column"], 1):
            column_search = column_search if column_search is not None else PhpArray()
            column_search[row["data"]] = row["data"]
        fld["abc_index"] = ""
        if not loose_eq(row["data"], "index"):
            fld[row["data"]] = row["data"]
    sort = sort if sort is not None else PhpArray()
    query = None
    p = to_str(page) if not isinstance(page, (list, dict)) else page

    if p == "vendor_detail":
        fld["abc_index"] = "V.vendor_id as abc_index"
        query = qb.table("vendor as V").select(_sel(fld)).where("V.company_detail_id", _company())
    elif p == "delivery_charges":
        fld["abc_index"] = "V.id as abc_index"
        query = qb.table("delivery_charges as V").select(_sel(fld))
    elif p == "uploadpdf":
        fld["abc_index"] = "V.id as abc_index"
        fld["pdf"] = RAW("concat('" + base_url + "/uploads/category_img/menupdf.pdf') as pdf")
        query = qb.table("menupdf as V").select(_sel(fld))
    elif p == "summary":
        query = qb.table("order_items as oi").join("orders as o", "oi.order_id", "=", "o.order_id") \
            .where("o.payment_status", 1).whereNotIn("o.vendor_id", [6, 8]) \
            .whereRaw("JSON_CONTAINS(status, '{\"status\": \"delivered\"}')") \
            .select("oi.item_name", RAW("SUM(oi.quantity) as quantity")).groupBy("oi.item_name").orderByDesc("quantity")
    elif p == "users":
        fld["abc_index"] = "V.id as abc_index"
        query = qb.table("kpusers as V")
        if not empty(coalesce(sort, "select_restaurant")):
            query.where("V.organization", sort["select_restaurant"])
        query.orderBy("V.id", "DESC").select(_sel(fld))
    elif p == "fdusers":
        fld["abc_index"] = "V.id as abc_index"
        query = qb.table("feedback_kp as V").where("V.company_id", _company()).select(_sel(fld))
    elif p == "room_bookings":
        fld["abc_index"] = "V.id as abc_index"
        fld["room_id"] = "rooms.title as room_id"
        fld["customer_id"] = "users.user_name as customer_id"
        fld["feature_id"] = "rooms_feature.title as feature_id"
        fld["status_booking"] = "V.status as status_booking"
        fld["txn_id"] = "PB.txn_id as txn_id"
        fld["status"] = "PB.status as status"
        query = qb.table("room_bookings as V").leftJoin("rooms", "rooms.id", "=", "V.room_id") \
            .leftJoin("rooms_feature", "rooms_feature.id", "=", "V.feature_id") \
            .leftJoin("payment_response_bookings as PB", "PB.booking_id", "=", "V.id") \
            .join("users", "users.id", "=", "V.customer_id").select(_sel(fld)).orderBy("V.id", "desc")
    elif p == "rooms":
        fld["abc_index"] = "V.id as abc_index"
        query = qb.table("rooms as V").select(_sel(fld))
    elif p == "rooms_feature":
        fld["abc_index"] = "V.id as abc_index"
        query = qb.table("rooms_feature as V").select(_sel(fld))
    elif p == "orders":
        fld["abc_index"] = "O.order_id as abc_index"
        fld["status"] = RAW(ORDER_STATUS)
        fld["payment_status"] = RAW(ORDER_PAYMENT_CASE)
        fld["billing_date"] = RAW("DATE(B.created_at) as billing_date")
        fld["total"] = RAW("SUM(OI.quantity) as total")
        fld["sale_amount"] = RAW("SUM(OI.quantity * OI.rate) as sale_amount")
        fld["gst"] = RAW("ROUND(O.tax, 2) as gst")
        fld["items"] = RAW(ORDERS_ITEMS)
        fld["time_diff_hours"] = RAW(ORDERS_HOURS)
        fld["delivery_time"] = RAW(ORDERS_DELIVERY)
        fld["discount"] = RAW("ROUND(O.discount, 2) as discount")
        fld["delivery_charges"] = RAW("ROUND(O.delivery_charge, 2) as delivery_charges")
        fld["net_sales"] = RAW("ROUND(O.grand_total, 2) as net_sales")
        fld["counter"] = "AR.customer_mobile_no as counter"
        query = qb.table("orders as O").join("order_items as OI", "OI.order_id", "=", "O.order_id") \
            .join("bills as B", "O.order_id", "=", "B.order_id").join("customers as AR", "AR.customer_id", "=", "O.uid") \
            .whereNotIn("O.vendor_id", [6, 8]).select(_sel(fld)) \
            .groupBy("O.order_id", "AR.customer_mobile_no", "B.created_at").orderBy("B.created_at", "DESC")
        _orders_filters(query, sort)
    elif p == "discount":
        fld["abc_index"] = "V.id as abc_index"
        query = qb.table("discount as V").select(_sel(fld))
    elif p == "notifications":
        fld["abc_index"] = "V.id as abc_index"
        fld["status"] = RAW("if(status=1,'Active','Inactive') as status")
        query = qb.table("notification_templates as V").orderBy("V.id", "DESC").select(_sel(fld))
    elif p == "reports":
        query = qb.table("notification_logs as V").join("notification_templates as PND", "PND.id", "=", "V.template_id") \
            .select(["V.id as abc_index", RAW("DATE(V.updated_at) as date"), "PND.title as template",
                     RAW("COUNT(V.id) as total")]) \
            .groupBy(RAW("DATE(V.updated_at)"), "PND.title").orderBy(RAW("DATE(V.updated_at)"), "DESC")
        if not empty(sort):
            if isset(sort, "month") and not loose_eq(sort["month"], "0"):
                query.whereMonth("V.updated_at", sort["month"])
    elif p == "broadcast":
        fld["abc_index"] = "V.id as abc_index"
        fld["status"] = RAW("if(V.status=1,'Active','Inactive') as status")
        fld["template_id"] = "PND.title as template_id"
        query = qb.table("notification_logs as V").join("notification_templates as PND", "PND.id", "=", "V.template_id") \
            .select(_sel(fld)).orderBy("V.id", "DESC")
    elif p == "procurement_detail":
        fld["abc_index"] = "PN.procurement_note_id as abc_index"
        for c in ("procurement_ref_no", "procurement_date", "total_quantity", "total", "cgst", "sgst", "igst"):
            fld[c] = "PN." + c
        fld["vendor_detail"] = RAW("concat(V.vendor_name,'<br>',V.vendor_city,', ',V.vendor_state) as vendor_detail")
        fld["ingredient_list"] = RAW("group_concat(concat('<b>',I.ingredient_name,' </b>[QNTY ',PND.quantity,' ',"
                                     "PND.ingredient_unit,' | Rate ',PND.rate,' | GST ',PND.ingredient_gst,'% | TOTAL Rs. ',"
                                     "PND.total,']') separator'<br>') as ingredient_list")
        fld["payment_status"] = RAW("if(payment_status=1,'Paid','In Process') as payment_status")
        fld["action"] = RAW("if(procurement_note_status=1,'1_Complete','0_In Process') as action")
        fld["download"] = RAW("concat('" + base_url + "/storage/pdf/procurement_note_',PN.procurement_note_id,'.pdf') as download")
        qb.statement("SET SESSION group_concat_max_len = 1000000;")
        query = qb.table("procurement_note as PN") \
            .join("procurement_note_detail as PND", "PND.procurement_note_id", "=", "PN.procurement_note_id") \
            .join("ingredient as I", "I.ingredient_id", "=", "PND.ingredient_id") \
            .join("vendor as V", "PN.vendor_id", "=", "V.vendor_id").select(_sel(fld)) \
            .where("PN.company_detail_id", _company()).groupBy("PN.procurement_note_id")
    elif p == "ingredient_purchase":
        date = "2023-July"
        fld["abc_index"] = "I.ingredient_id as abc_index"
        fld["ingredient_name"] = "I.ingredient_name"
        fld["rate"] = RAW("group_concat(PND.rate) as rate")
        fld["procurement_month"] = RAW("'" + date + "' as procurement_month")
        fld["ingredient_purchase"] = RAW("COALESCE(concat(COALESCE(sum(PND.quantity),0),' ',I.ingredient_unit),0) as ingredient_purchase")
        fld["opening_stock"] = RAW("COALESCE(concat(COALESCE(IOS.opening_stock,0),' ',I.ingredient_unit),0) as opening_stock")
        fld["total_quantity"] = RAW("(COALESCE(sum(PND.quantity),0)+COALESCE(IOS.opening_stock,0)) as total_quantity")
        fld["issued"] = RAW("COALESCE(Iss.issued,0) as issued")
        fld["balance"] = RAW("((COALESCE(sum(PND.quantity),0)+COALESCE(IOS.opening_stock,0))-COALESCE(Iss.issued,0)) as balance")
        fld["total_cost"] = RAW("COALESCE(round(sum(PND.quantity*rate),2),0) as total_cost")
        fld["gst"] = RAW("COALESCE(round(sum(PND.quantity*rate*PND.ingredient_gst/100),2),0) as gst")
        fld["document_amount"] = RAW("COALESCE(round(sum(PND.quantity*rate)-sum(PND.quantity*rate*PND.ingredient_gst/100),2),0) as document_amount")
        query = qb.table("ingredient as I") \
            .join("ingredient_category as IC", "IC.ingredient_category_id", "=", "I.ingredient_category_id") \
            .leftJoin(RAW("(SELECT ND.*,N.vendor_id from procurement_note_detail ND join procurement_note N on "
                          "N.procurement_note_id = ND.procurement_note_id where DATE_FORMAT(N.procurement_date,'%Y-%M') = '"
                          + date + "'  ) as PND"), "I.ingredient_id", "=", "PND.ingredient_id") \
            .leftJoin(RAW("(SELECT * from ingredient_opening_stock where effective_from = '" + date + "') as IOS"),
                      "IOS.ingredient_id", "=", "I.ingredient_id") \
            .leftJoin(RAW("(SELECT IND.ingredient_id,IND.ingredient_name,sum(IND.quantity) as issued FROM `issuing_note` as "
                          "`IN` join `issuing_note_detail` as IND on IND.issuing_note_id = IN.issuing_note_id where "
                          "IN.issuing_note_status = 1 and DATE_FORMAT(IN.issuing_date,'%Y-%M') = '" + date
                          + "' group by IND.ingredient_id) as Iss"), "Iss.ingredient_id", "=", "I.ingredient_id") \
            .leftJoin("vendor as V", "PND.vendor_id", "=", "V.vendor_id").select(_sel(fld)) \
            .where("IC.company_detail_id", _company()).groupBy("I.ingredient_id").orderBy("I.ingredient_name")
    elif p in ("issuing_detail", "issuing_detail_all"):
        fld["abc_index"] = "IN.issuing_note_id as abc_index"
        fld["issuing_ref_no"] = "IN.issuing_ref_no"
        fld["issuing_date"] = "IN.issuing_date"
        fld["total_quantity"] = "IN.total_quantity"
        if p == "issuing_detail_all":
            fld["counter"] = RAW("AR.name as counter")
        fld["ingredient_list"] = RAW(NOTE_LIST.replace("{a}", "IND"))
        fld["action"] = RAW("if(issuing_note_status=1,'1_Complete','0_In Process') as action")
        fld["download"] = RAW("concat('" + base_url + "/storage/pdf/issuing_note_',IN.issuing_note_id,'.pdf') as download")
        if p == "issuing_detail":
            qb.statement("SET SESSION group_concat_max_len = 1000000;")
        query = qb.table("issuing_note as IN").join("issuing_note_detail as IND", "IND.issuing_note_id", "=", "IN.issuing_note_id") \
            .join("ingredient as I", "I.ingredient_id", "=", "IND.ingredient_id")
        if p == "issuing_detail":
            query.select(_sel(fld)).where("IN.counter_no", auth_attr("aspirant_registration_id"))
        else:
            query.join("aspirant_registration as AR", "AR.aspirant_registration_id", "=", "IN.counter_no").select(_sel(fld))
        query.where("IN.company_detail_id", _company()).groupBy("IN.issuing_note_id")
    elif p in ("consumption_detail", "consumption_detail_all"):
        fld["abc_index"] = "IN.consumption_note_id as abc_index"
        fld["consumption_ref_no"] = "IN.consumption_ref_no"
        fld["consumption_date"] = "IN.consumption_date"
        fld["total_quantity"] = "IN.total_quantity"
        fld["ingredient_list"] = RAW(NOTE_LIST.replace("{a}", "IND"))
        fld["action"] = RAW("if(consumption_note_status=1,'1_Complete','0_In Process') as action")
        fld["download"] = RAW("concat('" + base_url + "/storage/pdf/consumption_note_',IN.consumption_note_id,'.pdf') as download")
        if p == "consumption_detail":
            qb.statement("SET SESSION group_concat_max_len = 1000000;")
            query = qb.table("consumption_note as IN") \
                .leftJoin("consumption_note_detail as IND", "IND.consumption_note_id", "=", "IN.consumption_note_id") \
                .join("ingredient as I", "I.ingredient_id", "=", "IND.ingredient_id") \
                .where("IN.counter_no", auth_attr("aspirant_registration_id")).where("IN.company_detail_id", _company()) \
                .select(_sel(fld)).groupBy("IN.consumption_note_id")
        else:
            query = qb.table("consumption_note as IN") \
                .join("consumption_note_detail as IND", "IND.consumption_note_id", "=", "IN.consumption_note_id") \
                .join("ingredient as I", "I.ingredient_id", "=", "IND.ingredient_id").select(_sel(fld)) \
                .where("IN.company_detail_id", _company()).groupBy("IN.consumption_note_id")
    elif p == "consumption_formula":
        fld["abc_index"] = "M.item_id as abc_index"
        fld["ingredient_list"] = RAW(NOTE_LIST.replace("{a}", "CF"))
        fld["total_quantity"] = RAW("sum(CF.quantity) as total_quantity")
        qb.statement("SET SESSION group_concat_max_len = 1000000;")
        query = qb.table("menu as M").join("menu_category as MC", "MC.menu_category_id", "=", "M.menu_category_id") \
            .leftJoin("consumption_formula as CF", "CF.item_id", "=", "M.item_id") \
            .leftJoin("ingredient as I", "I.ingredient_id", "=", "CF.ingredient_id").select(_sel(fld)) \
            .where("MC.company_detail_id", _company()).groupBy("M.item_id")
    elif p == "menu_category":
        fld["abc_index"] = "MC.menu_category_id as abc_index"
        fld["revision_name"] = "MC.menu_revision_id as quantity"
        fld["upload_photograph_menu_category"] = RAW("concat('" + base_url + "','/uploads/category_img/',menu_category_id,'.jpg') "
                                                     "as upload_photograph_menu_category")
        fld["active"] = RAW("if(active=1,'Show','Hide') as active")
        query = qb.table("menu_category as MC").select(_sel(fld)).where("MC.company_detail_id", _company())
    elif p == "menu":
        fld["abc_index"] = "M.item_id as abc_index"
        fld["upload_photograph_menu"] = RAW("concat('" + base_url + "','/uploads/item_img/',item_id,'.jpg') as upload_photograph_menu")
        fld["active"] = RAW("if(M.active=1,'Show','Hide') as active")
        fld["veg"] = RAW("if(veg=1,'VEG','NON VEG') as veg")
        query = qb.table("menu as M").join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
            .select(_sel(fld)).where("MC.company_detail_id", _company())
    elif p == "guest":
        fld["abc_index"] = "G.guest_id as abc_index"
        guest_type = coalesce(sort, "guest_type_id_option", default=1)
        city = coalesce(sort, "city_id_option")
        query = qb.table("guest as G").join("guest_type as GT", "GT.guest_type_id", "=", "G.guest_type_id") \
            .join("source_type as ST", "ST.source_type_id", "=", "G.source_type_id").select(_sel(fld)) \
            .where("G.guest_type_id", guest_type)
        if not empty(city):
            query.where("G.city", city)
    elif p == "delivered_orders":
        fld["abc_index"] = "O.order_id as abc_index"
        fld["billing_date"] = RAW("DATE(O.created_at) as billing_date")
        fld["total"] = RAW("SUM(OI.quantity) as total")
        fld["sale_amount"] = RAW("SUM(OI.quantity * OI.rate) as sale_amount")
        fld["gst"] = RAW("ROUND(O.tax, 2) as gst")
        fld["items"] = RAW(DELIVERED_ITEMS)
        fld["discount"] = RAW("ROUND(O.discount, 2) as discount")
        fld["delivery_charges"] = RAW("ROUND(O.delivery_charge, 2) as delivery_charges")
        fld["net_sales"] = RAW("ROUND(O.grand_total, 2) as net_sales")
        fld["status"] = RAW(ORDER_STATUS)
        fld["payment_status"] = RAW(ORDER_PAYMENT_CASE)
        fld["customer_mobile_no"] = "AR.customer_mobile_no as customer_mobile_no"
        inner = qb.table("orders as O").leftJoin("order_items as OI", "OI.order_id", "=", "O.order_id") \
            .leftJoin("bills as B", "O.order_id", "=", "B.order_id").join("customers as AR", "AR.customer_id", "=", "O.uid") \
            .select(_sel(fld)).whereNotIn("O.vendor_id", [6, 8]) \
            .groupBy("O.order_id", "AR.customer_mobile_no", "B.created_at").orderBy("B.created_at", "DESC")
        _orders_filters(inner, sort)
        query = qb.table(inner)
    elif p in ("order_detail1", "order_detail"):
        cols = list(ORDER_DETAIL_COLUMNS)
        q = qb.table("orders as o").leftJoin("drivers as d", "o.driver_id", "=", "d.id") \
            .leftJoin("order_items as oi", "o.order_id", "=", "oi.order_id") \
            .leftJoin("customer_address as ca", "o.address", "=", "ca.customer_address_id") \
            .leftJoin("customers as c", "c.customer_id", "=", "o.uid") \
            .leftJoin("payment_response as pr", "pr.orders_order_id", "=", "o.order_id")
        if p == "order_detail1":
            cols += ["o.order_to", "o.name", "o.mobile as kpmobile", "o.address as kpaddress", "o.container_charges"]
            rows = q.select(cols).groupBy("o.order_id").where("o.vendor_id", _company()).orderBy("o.order_id", "desc").get()
        else:
            rows = q.select(cols).groupBy("o.order_id").orderBy("o.order_id", "desc").where("o.vendor_id", "1").get()
        _attach_order_extras(rows)
        return {"data": rows, "status": _view_order_flag()}
    elif p == "guest_event_detail":
        fld["abc_index"] = "GED.guest_event_detail_id as abc_index"
        query = qb.table("guest_event_detail as GED").join("guest as G", "G.guest_id", "=", "GED.guest_id") \
            .join("adv_source_name  as ASN", "GED.adv_source_name_id", "=", "ASN.adv_source_name_id", "left") \
            .join("event_type  as ET", "GED.event_type_id", "=", "ET.event_type_id", "left") \
            .join("premises  as P", "GED.premises_id", "=", "P.premises_id", "left") \
            .join("guest_type  as GT", "G.guest_type_id", "=", "GT.guest_type_id", "left") \
            .join("source_type  as ST", "G.source_type_id", "=", "ST.source_type_id", "left").select(_sel(fld))
    elif p == "executive_visit_detail":
        query = qb.table("executive_visit_detail as EVD").join("guest as G", "G.guest_id", "=", "EVD.guest_id") \
            .join("relation_status_type as RST", "EVD.relation_status_type_id", "=", "RST.relation_status_type_id", "left") \
            .join("guest_type as GT", "G.guest_type_id", "=", "GT.guest_type_id", "left") \
            .select("EVD.executive_visit_detail_id as abc_index", RAW("EVD.*"), RAW("G.* EXCEPT(G.guest_id)"), RAW("RST.*"),
                    RAW("GT.*"))
    elif p == "room_occupancy":
        fld["abc_index"] = "RO.room_occupancy_id as abc_index"
        query = qb.table("room_occupancy as RO").join("guest as G", "G.guest_id", "=", "RO.guest_id") \
            .join("adv_source_name  as ASN", "RO.adv_source_name_id", "=", "ASN.adv_source_name_id", "left") \
            .join("guest_type  as GT", "G.guest_type_id", "=", "GT.guest_type_id", "left") \
            .join("source_type  as ST", "G.source_type_id", "=", "ST.source_type_id", "left").select(_sel(fld))
    elif p == "guest_comment_card":
        query = qb.table("guest_comment_card as GCC").join("guest as G", "G.guest_id", "=", "GCC.guest_id") \
            .select(["guest_comment_card_id as abc_index", "name", "contact_no", "GCC.guest_comment_card_id as index"]
                    + COMMENT_CARD_FIELDS)
    elif p == "privilege_card_detail":
        fld["abc_index"] = "PCD.privilege_card_detail_id as abc_index"
        query = qb.table("privilege_card_detail as PCD").join("guest as G", "G.guest_id", "=", "PCD.guest_id") \
            .join("privilege_card  as PC", "PCD.privilege_card_id", "=", "PC.privilege_card_id", "left").select(_sel(fld))
    elif p == "privilege_card":
        fld["abc_index"] = "PC.privilege_card_id as abc_index"
        query = qb.table("privilege_card as PC").select(_sel(fld))
    elif p == "serving_table":
        fld["abc_index"] = "ST.serving_table_id as abc_index"
        fld["active"] = RAW("if(ST.active=1,'Active','Inactive')")
        query = qb.table("serving_table as ST").select(_sel(fld)).where("ST.active", 1).where("ST.company_detail_id", _company())
    elif p == "ingredient_category":
        fld["abc_index"] = "IC.ingredient_category_id as abc_index"
        fld["upload_photograph_ingredient_category"] = RAW(
            "concat('" + base_url + "','/public/uploads/category_img/',ingredient_category_id,'.jpg') as upload_photograph_ingredient_category")
        query = qb.table("ingredient_category as IC").select(_sel(fld)).where("IC.company_detail_id", _company()) \
            .where("IC.active", 1)
    elif p == "ingredient":
        fld["abc_index"] = "I.ingredient_id as abc_index"
        query = qb.table("ingredient as I").join("ingredient_category as IC", "I.ingredient_category_id", "=",
                                                 "IC.ingredient_category_id") \
            .select(_sel(fld)).where("IC.company_detail_id", _company()).where("I.active", 1)
    elif p in ("bill_detail", "bill_detail_all"):
        fld["abc_index"] = "B.bill_id as abc_index"
        fld["item_detail"] = RAW("group_concat(concat(BD.item_name,' <b>Q[',BD.quantity,']</b>') separator'<br>') as item_detail")
        if p == "bill_detail":
            query = qb.table("bill as B").join("bill_detail as BD", "BD.bill_id", "=", "B.bill_id") \
                .join("bill_payment_mode as PM", "PM.payment_mode_id", "=", "B.payment_mode_id").select(_sel(fld)) \
                .where("B.counter_no", auth_attr("aspirant_registration_id")).groupBy("B.bill_id") \
                .orderBy("billing_date", "DESC").orderBy("bill_no", "DESC")
        else:
            fld["counter"] = RAW("AR.name as counter")
            query = qb.table("bill as B").join("bill_detail as BD", "BD.bill_id", "=", "B.bill_id") \
                .join("bill_payment_mode as PM", "PM.payment_mode_id", "=", "B.payment_mode_id") \
                .join("aspirant_registration as AR", "AR.aspirant_registration_id", "=", "B.counter_no").select(_sel(fld)) \
                .where("B.company_detail_id", _company()).groupBy("B.bill_id")
            if isset(sort, "billing_counter") and not loose_eq(sort["billing_counter"], ""):
                query.where("B.counter_no", sort["billing_counter"])
    elif p == "counter_manager":
        fld["abc_index"] = "A.aspirant_registration_id as abc_index"
        query = qb.table("aspirant_registration as A").where("user_type", 2).where("A.company_detail_id", _company()) \
            .select(_sel(fld))
    elif p == "executive":
        fld["abc_index"] = "A.aspirant_registration_id as abc_index"
        query = qb.table("aspirant_registration as A").where("user_type", 6).select(_sel(fld))
    elif p == "driver":
        fld["abc_index"] = "D.id as abc_index"
        query = qb.table("drivers as D").select(_sel(fld))
    elif p == "total_sale":
        fld["abc_index"] = "BD.item_id as abc_index"
        fld["item_consumed"] = RAW("sum(BD.quantity) as item_consumed")
        fld["total"] = RAW("sum(BD.quantity) as total")
        fld["sale_amount"] = RAW("sum(BD.rate*BD.quantity) as sale_amount")
        fld["gst"] = RAW("sum(round(BD.rate*BD.quantity*BD.item_gst/100,2)) as gst")
        fld["net_sales"] = RAW("(sum(BD.rate)-sum(round(BD.rate*BD.item_gst/100,2))) as net_sales")
        query = qb.table("bill_detail as BD").join("bill as B", "BD.bill_id", "=", "B.bill_id").select(_sel(fld)) \
            .where("B.counter_no", auth_attr("aspirant_registration_id")).where("B.company_detail_id", _company()) \
            .groupBy("BD.item_id").orderBy("BD.item_name", "ASC")
    elif p in ("daily_sale", "daily_sale_all"):
        fld["abc_index"] = "BD.item_id as abc_index"
        fld["billing_date"] = "B.billing_date"
        fld["item_consumed"] = RAW("sum(BD.quantity) as item_consumed")
        fld["total"] = RAW("sum(BD.quantity) as total")
        fld["sale_amount"] = RAW("sum(BD.quantity*BD.rate) as sale_amount")
        fld["gst"] = RAW("sum(round(BD.quantity*BD.rate*BD.item_gst/100,2)) as gst")
        fld["net_sales"] = RAW("(sum(BD.quantity*BD.rate)-sum(round(BD.quantity*BD.rate*BD.item_gst/100,2))) as net_sales")
        if p == "daily_sale_all":
            fld["counter"] = RAW("AR.name as counter")
        query = qb.table("bill_detail as BD").join("bill as B", "BD.bill_id", "=", "B.bill_id") \
            .join("aspirant_registration as AR", "AR.aspirant_registration_id", "=", "B.counter_no").select(_sel(fld))
        if p == "daily_sale":
            query.where("B.counter_no", auth_attr("aspirant_registration_id"))
        query.where("B.company_detail_id", _company()).groupBy("B.billing_date", "B.counter_no", "BD.item_id") \
            .orderBy("B.billing_date", "DESC").orderBy("B.counter_no", "ASC").orderBy("BD.item_name", "ASC")
    elif p == "daily_sale_consolidated":
        modes = qb.table("bill_payment_mode as BPM").orderBy("payment_mode").where("BPM.company_detail_id", _company()).get()
        fld["abc_index"] = "BD.item_id as abc_index"
        fld["billing_date"] = "B.billing_date"
        parts = None
        for row in modes:
            parts = parts if parts is not None else []
            parts.append("'Payment Mode [" + to_str(row["payment_mode"]) + "] &nbsp<b>',(SUM(CASE WHEN B.payment_mode_id = '"
                         + to_str(row["payment_mode_id"]) + "' THEN BD.quantity*BD.rate ELSE 0 END)),'</b>','<br>'")
        if parts is None:
            raise PhpError("Undefined variable $sub_string")
        fld["payment_mode"] = RAW("concat(" + ",".join(parts) + ") as payment_mode")
        fld["gst"] = RAW("sum(round(BD.quantity*BD.rate*BD.item_gst/100,2)) as gst")
        fld["total_sales"] = RAW("(sum(BD.quantity*BD.rate)) as total_sales")
        query = qb.table("bill_detail as BD").join("bill as B", "BD.bill_id", "=", "B.bill_id") \
            .join("bill_payment_mode as BPM", "BPM.payment_mode_id", "=", "B.payment_mode_id") \
            .join("aspirant_registration as AR", "AR.aspirant_registration_id", "=", "B.counter_no").select(_sel(fld)) \
            .where("B.counter_no", auth_attr("aspirant_registration_id")).where("B.company_detail_id", _company()) \
            .groupBy("B.billing_date", "B.counter_no").orderBy("B.billing_date", "DESC").orderBy("B.counter_no", "ASC") \
            .orderBy("BD.item_name", "ASC")
    elif p == "daily_sale_consolidated_all":
        fld["abc_index"] = "BD.item_id as abc_index"
        fld["billing_date"] = "B.billing_date"
        fld["amount_cash"] = RAW("SUM(CASE WHEN B.payment_mode_id = '1' THEN BD.quantity*BD.rate ELSE 0 END) AS amount_cash")
        fld["amount_upi"] = RAW("SUM(CASE WHEN B.payment_mode_id = '3' THEN BD.quantity*BD.rate ELSE 0 END) AS amount_upi")
        fld["gst"] = RAW("sum(round(BD.quantity*BD.rate*BD.item_gst/100,2)) as gst")
        fld["total_sales"] = RAW("(sum(BD.quantity*BD.rate)) as total_sales")
        fld["counter"] = RAW("AR.name as counter")
        query = qb.table("bill_detail as BD").join("bill as B", "BD.bill_id", "=", "B.bill_id") \
            .join("bill_payment_mode as BPM", "BPM.payment_mode_id", "=", "B.payment_mode_id") \
            .join("aspirant_registration as AR", "AR.aspirant_registration_id", "=", "B.counter_no").select(_sel(fld)) \
            .where("B.company_detail_id", _company()).groupBy("B.billing_date", "B.counter_no") \
            .orderBy("B.billing_date", "DESC").orderBy("B.counter_no", "ASC")
    elif p == "kitchen_order_ticket":
        fld["abc_index"] = "TO.table_order_id as abc_index"
        fld["item_detail"] = RAW("group_concat(concat(TOD.item_name,' <b>Q[',TOD.quantity,']</b>') separator'<br>') as item_detail")
        fld["total_quantity"] = "TO.total_quantity"
        fld["total"] = "TO.total"
        fld["bill_no"] = "B.bill_no"
        fld["download"] = RAW("'' as download")
        query = qb.table("table_order as TO").join("table_order_detail as TOD", "TOD.table_order_id", "=", "TO.table_order_id") \
            .join("serving_table as ST", "ST.serving_table_id", "=", "TO.serving_table_id") \
            .join("bill as B", "B.bill_id", "=", "TO.bill_id").select(_sel(fld)).where("TO.create_bill", 0) \
            .groupBy("TO.table_order_id").orderBy("ordering_date", "DESC").orderBy("B.bill_no", "ASC") \
            .orderBy("table_order_no", "DESC")

    if query is None:
        return {"length": 0}
    if columns is None:
        raise PhpError("Undefined variable $columns")
    if column_search is None:
        raise PhpError("Undefined variable $column_search")
    return pagination_search(query, columns, column_search, page_index, page_size, sort_id, sort_status, search)


# ----------------------------------------------------------------------------- get_form_data ---

def _column(rows, key):
    """array_column($rows, $key): rows without the key are skipped."""
    return [r[key] for r in rows if isinstance(r, dict) and key in r]


def get_form_data(lreq, v2, index_id, field1):
    req = PhpArray(lreq.all())
    field_ids = _column(field1, "field_id")
    for v in field1:
        fid = arr(v, "field_id")
        if fid not in req and loose_eq(v2, "add"):
            req[fid] = ""
    types = _column(field1, "type")

    def type_of(key):
        idx = _search(key, field_ids)
        return arr(types, 0 if idx is False else idx)

    overrides = {}
    req_key = None
    check_box_list, count_i, count_q = PhpArray(), PhpArray(), PhpArray()
    for key in list(req.keys()):
        value = req[key]
        split = to_str(key).split("-")
        if _in_array(split[0], field_ids):
            kind = type_of(split[0])
            if loose_eq(kind, "check_box_list"):
                req_key = req_key if req_key is not None else []
                req_key.append(split[0])
                if loose_eq(value, "true") and not loose_eq(arr(split, 1), "S"):
                    check_box_list.setdefault(split[0], [])
                    check_box_list[split[0]].append(split[1])
                del req[key]
            elif loose_eq(kind, "check_box_list_count"):
                if len(split) > 1:
                    req_key = req_key if req_key is not None else []
                    req_key.append(split[0])
                    if loose_eq(split[1], "I"):
                        if loose_eq(value, "true") and not loose_eq(arr(split, 2), "S"):
                            count_i.setdefault(split[0], PhpArray())
                            count_i[split[0]][split[2]] = split[2]
                    elif loose_eq(split[1], "Q"):
                        count_q.setdefault(split[0], PhpArray())
                        count_q[split[0]][arr(split, 2)] = value
                del req[key]
    if req_key is not None:
        seen = []
        for v in req_key:
            if v in seen:
                continue
            seen.append(v)
            if isset(check_box_list, v):
                req[v] = ",".join(to_str(x) for x in check_box_list[v])
                del check_box_list[v]
            elif isset(count_i, v):
                parts = []
                for kk in count_i[v]:
                    parts.append(to_str(count_i[v][kk]) + "|" + to_str(arr(arr(count_q, v), kk)))
                req[v] = ",".join(parts)
                count_i.pop(v, None)
                count_q.pop(v, None)
            else:
                req[v] = ""
            overrides[v] = req[v]
    table_field, rules = PhpArray(), PhpArray()
    any_field = False
    for key in list(req.keys()):
        split = to_str(key).split("-")
        if _in_array(split[0], field_ids):
            any_field = True
            idx = _search(split[0], field_ids)
            row = field1[idx]
            if loose_eq(type_of(split[0]), "file"):
                table_field[split[0]] = lreq.file(to_str(row["field_id"]))
            elif key in overrides:
                table_field[split[0]] = overrides[key]
            else:
                table_field[split[0]] = request_get(lreq, key)
            rules[split[0]] = row["validation"]
    if not any_field:
        raise PhpError("Undefined variable $table_field")
    return {"table_field": table_field, "attr_rule_check": rules, "action": v2, "index_id": index_id}


def request_get(lreq, key):
    """$request->$key (Request::__get): Arr::get($request->all(), $key) with dot notation, a null value
    or a missing key falling back to the route parameter of that name."""
    allv = lreq.all()
    key = to_str(key)
    value = allv.get(key) if key in allv else (kernel.data_get(allv, key) if "." in key else None)
    return value if value is not None else lreq.params.get(key)


def _in_array(needle, haystack) -> bool:
    return any(loose_eq(needle, h) for h in haystack)


def _search(needle, haystack):
    for i, h in enumerate(haystack):
        if loose_eq(needle, h):
            return i
    return False


# ----------------------------------------------------------------------------- get_back_data ---

BACK_DATA = {
    "product_category": ("product_category", "product_category_id"), "product": ("product", "product_id"),
    "notifications": ("notification_templates", "id"), "vendor_detail": ("vendor", "vendor_id"),
    "discount": ("discount", "id"), "rooms": ("rooms", "id"), "rooms_feature": ("rooms_feature", "id"),
    "delivery_charges": ("delivery_charges", "id"), "component_category": ("component_category", "component_category_id"),
    "component": ("component", "component_id"), "menu_category": ("menu_category", "menu_category_id"),
    "menu": ("menu", "item_id"), "guest": ("guest", "guest_id"), "guest_comment_card": ("guest_comment_card", "guest_comment_card_id"),
    "guest_event_detail": ("guest_event_detail", "guest_event_detail_id"), "privilege_card": ("privilege_card", "privilege_card_id"),
    "room_occupancy": ("room_occupancy", "room_occupancy_id"),
    "privilege_card_detail": ("privilege_card_detail", "privilege_card_detail_id"),
    "ingredient_category": ("ingredient_category", "ingredient_category_id"), "ingredient": ("ingredient", "ingredient_id"),
    "serving_table": ("serving_table", "serving_table_id"), "driver": ("drivers", "id"),
    "procurement_detail": ("procurement_note", "procurement_note_id"),
}


def get_back_data(page, v2):
    p = to_str(page)
    if p == "room_bookings":
        return qb.table("room_bookings").select("*", "status as status_booking").where("id", arr(v2, 1)).first()
    if p == "requisition_note":
        return qb.table("production_note as PN").join("requisition_note as RN", "RN.production_note_id", "=", "PN.production_note_id") \
            .select(["PN.*", RAW("group_concat(concat(RN.component_id,'|',RN.component_quantity)) as component_list_kanban")]) \
            .where("PN.production_note_id", arr(v2, 1)).groupBy("PN.production_note_id").first()
    if p in ("counter_manager", "executive"):
        row = qb.table("aspirant_registration as A").where("aspirant_registration_id", arr(v2, 1)).first()
        if row is None:
            raise PhpError('Attempt to read property "view_order" on null')
        row["view_order"] = 1 if strtolower(row["view_order"]) == "true" else 0
        return row
    if p in BACK_DATA:
        table, key = BACK_DATA[p]
        return qb.table(table).where(key, arr(v2, 1)).first()
    return None


# -------------------------------------------------------------------------------- store_data ---

def _ok(stored):
    return kernel.json({"success": "data updated"}) if stored else kernel.json({"error": "420"})


def _move_upload(file, folder: str, filename: str) -> None:
    if file is None:
        return
    from .c_customer import uploads_dir
    target = uploads_dir() / folder
    target.mkdir(parents=True, exist_ok=True)
    file.save(str(target / filename))


def _bcrypt(value) -> str:
    from ..core.passwords import hash_password
    return hash_password(to_str(value))


# page => (table, key column, add company_detail_id on insert)
SIMPLE_STORE = {
    "serving_table": ("serving_table", "serving_table_id", True), "rooms_feature": ("rooms_feature", "id", False),
    "discount": ("discount", "id", False), "delivery_charges": ("delivery_charges", "id", False),
    "guest": ("guest", "guest_id", False), "guest_comment_card": ("guest_comment_card", "guest_comment_card_id", False),
    "guest_event_detail": ("guest_event_detail", "guest_event_detail_id", False),
    "room_occupancy": ("room_occupancy", "room_occupancy_id", False),
    "privilege_card_detail": ("privilege_card_detail", "privilege_card_detail_id", False),
    "ingredient_category": ("ingredient_category", "ingredient_category_id", True),
    "ingredient": ("ingredient", "ingredient_id", False), "vendor_detail": ("vendor", "vendor_id", True),
    "privilege_card": ("privilege_card", "privilege_card_id", False),
}


def _plain(form: PhpArray) -> dict:
    """Values for insert()/update(): an uploaded file is bound as a string (PDO casts the object)."""
    return {k: (to_str(v.filename) if hasattr(v, "filename") and hasattr(v, "save") else v) for k, v in form.items()}


def store_data(page, v2, fd):
    form = PhpArray(fd["table_field"])
    if isset(fd, "extra_field"):
        for row in explode("*", fd["extra_field"]):
            v = explode("|", row)
            form[v[0]] = arr(v, 1)
    parts = explode("_", v2)
    action = parts[0]
    p = to_str(page)
    stored = None

    def index():
        return arr(parts, 1)

    if p == "menu_category":
        if action == "edit":
            idx = index()
            update = {"menu_category_name": arr(form, "menu_category_name"), "menu_revision_id": "1",
                      "active": arr(form, "active"), "order": arr(form, "order")}
            qb.table("menu_category").where("menu_category_id", idx).update(update)
            if isset(form, "upload_photograph_menu_category"):
                _move_upload(form["upload_photograph_menu_category"], "category_img", to_str(idx) + ".jpg")
            qb.table("menu").where("menu_category_id", idx).update({"active": arr(form, "active")})
            stored = 1
        elif action == "add":
            form["company_detail_id"] = _company()
            insert = {"menu_category_name": arr(form, "menu_category_name"), "company_detail_id": form["company_detail_id"],
                      "menu_revision_id": "1", "active": arr(form, "active"), "order": arr(form, "order")}
            new_id = qb.table("menu_category").insertGetId(insert)
            stored = 1
            if isset(form, "upload_photograph_menu_category"):
                _move_upload(form["upload_photograph_menu_category"], "category_img", f"{new_id}.jpg")
        return _ok(_defined(stored))
    if p == "uploadpdf":
        if action == "edit":
            index()
            if isset(form, "pdf"):
                _move_upload(form["pdf"], "category_img", "menupdf.pdf")
            stored = 1
        elif action == "add":
            if isset(form, "pdf"):
                _move_upload(form["pdf"], "category_img", "menupdf.pdf")
            stored = 1
        return _ok(_defined(stored))
    if p in SIMPLE_STORE:
        table, key, with_company = SIMPLE_STORE[p]
        if action == "edit":
            qb.table(table).where(key, index()).update(_plain(form))
            stored = 1
        elif action == "add":
            if with_company:
                form["company_detail_id"] = _company()
            stored = qb.table(table).insert(_plain(form))
        return _ok(_defined(stored))
    if p == "room_bookings":
        if action == "edit":
            idx = index()
            form["status"] = arr(form, "status_booking")
            form.pop("status_booking", None)
            qb.table("room_bookings").where("id", idx).update(_plain(form))
            stored = 1
        elif action == "add":
            form["status"] = arr(form, "status_booking")
            stored = qb.table("room_bookings").insert(_plain(form))
        return _ok(_defined(stored))
    if p == "rooms":
        if action == "edit":
            idx = index()
            qb.table("rooms").where("id", idx).update(_plain(form))
            if isset(form, "image"):
                _move_upload(form["image"], "rooms_img", to_str(idx) + ".jpg")
            stored = 1
        elif action == "add":
            insert = {k: arr(form, k) for k in ("title", "description", "price", "features", "amenities")}
            new_id = qb.table("rooms").insertGetId(insert)
            if isset(form, "image"):
                _move_upload(form["image"], "rooms_img", f"{new_id}.jpg")
            stored = 1
        return _ok(_defined(stored))
    if p == "broadcast":
        if action == "edit":
            qb.table("notification_logs").where("id", index()).update(_plain(form))
            stored = 1
        elif action == "add":
            users = qb.table("customers").get()
            template = qb.table("notification_templates").where("id", arr(form, "template_id")).first()
            for u in users:
                content = to_str(prop(template, "content")).replace("{{user_name}}", to_str(u["customer_name"]))
                qb.table("notification_logs").insert({"template_id": form["template_id"], "user_id": u["customer_id"],
                                                      "payload": content, "status": 1})
            stored = 1
        return _ok(_defined(stored))
    if p == "notifications":
        if action == "edit":
            idx = index()
            qb.table("notification_templates").where("id", idx).update(_plain(form))
            qb.table("notification_logs").where("template_id", idx).update({"status": arr(form, "status")})
            stored = 1
        elif action == "add":
            stored = qb.table("notification_templates").insert(_plain(form))
        return _ok(_defined(stored))
    if p == "menu":
        cols = ("item_name", "menu_category_id", "rate", "item_gst", "item_description", "veg", "active")
        if action == "edit":
            idx = index()
            qb.table("menu").where("item_id", idx).update({k: arr(form, k) for k in cols})
            if isset(form, "upload_photograph_menu"):
                _move_upload(form["upload_photograph_menu"], "item_img", to_str(idx) + ".jpg")
            stored = 1
        elif action == "add":
            new_id = qb.table("menu").insertGetId({k: arr(form, k) for k in cols})
            stored = 1
            if isset(form, "upload_photograph_menu"):
                _move_upload(form["upload_photograph_menu"], "item_img", f"{new_id}.jpg")
        return _ok(_defined(stored))
    if p == "counter_manager":
        form["email_active"] = 1
        form["password"] = _bcrypt(arr(form, "password"))
        if action == "edit":
            qb.table("aspirant_registration").where("aspirant_registration_id", index()).update(_plain(form))
            stored = 1
        elif action == "add":
            form["user_type"] = 2
            stored = qb.table("aspirant_registration").insert(_plain(form))
        return _ok(_defined(stored))
    if p == "executive":
        form["email_active"] = 1
        if not empty(coalesce(form, "password")):
            form["password"] = _bcrypt(form["password"])
        else:
            form.pop("password", None)
        if action == "edit":
            qb.table("aspirant_registration").where("aspirant_registration_id", index()).update(_plain(form))
            stored = 1
        elif action == "add":
            form["user_type"] = 6
            stored = qb.table("aspirant_registration").insert(_plain(form))
        return _ok(_defined(stored))
    if p == "driver":
        if action == "edit":
            qb.table("drivers").where("id", index()).update(_plain(form))
            stored = 1
        elif action == "add":
            form["password"] = _bcrypt(arr(form, "mobile"))
            stored = qb.table("drivers").insert(_plain(form))
        return _ok(_defined(stored))
    if p == "bill_detail":
        if action == "edit":
            qb.table("bill").where("bill_id", index()).update(_plain(form))
            stored = 1
        return _ok(_defined(stored))
    return None


def _defined(stored):
    if stored is None:
        raise PhpError("Undefined variable $stored")
    return stored


# ------------------------------------------------------------------------------- delete_data ---

DELETE_RETURN = {"product_category": ("product_category", "product_category_id"), "product": ("product", "product_id"),
                 "executive": ("aspirant_registration", "aspirant_registration_id"),
                 "notifications": ("notification_templates", "id"), "driver": ("drivers", "id"),
                 "product_indexing": ("product_indexing", "product_indexing_id")}
DELETE_MSG = {"broadcast": ("notification_logs", "id"), "fdusers": ("feedback_kp", "id"),
              "component": ("component", "component_id"), "component_category": ("component_category", "component_category_id"),
              "product_bom": ("product_bom", "bom_id"), "rooms": ("rooms", "id"), "users": ("kpusers", "id"),
              "delivery_charges": ("delivery_charges", "id"), "customer": ("customer", "customer_id"),
              "menu": ("menu", "item_id"), "privilege_card": ("privilege_card", "privilege_card_id"),
              "guest": ("guest", "guest_id"), "guest_comment_card": ("guest_comment_card", "guguest_comment_card_id"),
              "guest_event_detail": ("guest_event_detail", "guest_event_detail_id"),
              "privilege_card_detail": ("privilege_card_detail", "privilege_card_detail_id"),
              "room_occupancy": ("room_occupancy", "room_occupancy_id")}
MODULE_TABLES = {1: ("admission_module", "module_id"), 2: ("admission_module_section", "module_section_id"),
                 3: ("admission_module_sub_section", "module_sub_section_id"), 4: ("admission_module_field", "module_field_id")}


def delete_data(page, v2):
    """Returns an int (sent as a plain text body), a JSON response or None (empty body)."""
    parts = explode("_", v2)
    index = arr(parts, 1)
    p = to_str(page)
    deleted = _UNDEF
    if p in DELETE_RETURN:
        table, key = DELETE_RETURN[p]
        return qb.table(table).where(key, index).delete()
    if p in DELETE_MSG:
        table, key = DELETE_MSG[p]
        deleted = qb.table(table).where(key, index).delete()
    elif p == "menu_category":
        # ->delete(array("active" => 0)) deletes by "menu_category.id" (a column that does not exist)
        deleted = qb.table("menu_category").where("menu_category_id", index).where("menu_category.id", "=", 0).delete()
    elif p == "ingredient":
        deleted = qb.table("ingredient").where("ingredient_id", index).update({"active": 0})
    elif p == "ingredient_category":
        deleted = qb.table("ingredient_category").where("ingredient_category_id", index).update({"active": 0})
    elif p == "admission_module":
        level = arr(parts, 2)
        for n, (table, key) in MODULE_TABLES.items():
            if loose_eq(level, n):
                return qb.table(table).where(key, index).delete()
        deleted = _UNDEF
    if deleted is _UNDEF:
        raise PhpError("Undefined variable $detlete_data")
    if deleted:
        return kernel.json({"success": "Data Deleted Successfuly"})
    return kernel.json({"error": "No Data found to delete"})


_UNDEF = object()


# ------------------------------------------------------------------------ page action buttons ---

def _status_of(table, key, id_, column):
    return prop(qb.table(table).where(key, id_).first(), column)


def page_action_button(controller, page, id_):
    id_ = arr(explode("_", id_), 1)
    p = to_str(page)
    if p == "production_note":
        if loose_eq(_status_of("production_note", "production_note_id", id_, "production_note_status"), 0):
            return {"msg": "Would You like to change the status of this Production Note to complete", "status": "0"}
        return {"msg": "The Components have already been Completed", "status": "1"}
    if p == "requisition_note":
        issued = prop(qb.table("production_note as PN").join("requisition_note as RN", "RN.production_note_id", "=",
                                                             "PN.production_note_id")
                      .where("PN.production_note_id", id_).first(), "component_issued")
        if loose_eq(issued, 0):
            exist = prop(qb.table("production_note as PN")
                         .join("requisition_note as RN", "RN.production_note_id", "=", "PN.production_note_id")
                         .join("component as C", "C.component_id", "=", "RN.component_id")
                         .select([RAW("if(count(C.component_id)=sum(if(C.component_current_stock>=RN.component_quantity,1,0)),1,0) as exist")])
                         .where("PN.production_note_id", id_).groupBy("PN.production_note_id").first(), "exist")
            if loose_eq(exist, 0):
                return {"msg": "The component is out of stock, Could not Change status to issued", "status": "1"}
            return {"msg": "Would You like to Issue the Components as per this Requisition Note", "status": "0"}
        return {"msg": "The Components have already been Issued", "status": "1"}
    if p == "purchase_order":
        if loose_eq(_status_of("purchase_order", "purchase_order_id", id_, "purchase_order_status"), 0):
            return {"msg": "Would You like to Procure the Components as per this Purchase Order", "status": "0"}
        return {"msg": "The Components have already been Procured", "status": "1"}
    if p == "issuing_detail_all":
        if loose_eq(_status_of("issuing_note", "issuing_note_id", id_, "issuing_note_status"), 0):
            return {"msg": "Would You like to Issue the Ingrediens as per this Issuing Note", "status": "0"}
        return {"msg": "The Ingrediens have already been Issued", "status": "1"}
    if p == "order":
        if loose_eq(_status_of("order", "order_id", id_, "order_status"), 0):
            exist = prop(qb.table("order as O").join("customer as C", "C.customer_id", "=", "O.customer_id")
                         .join("order_detail as OD", "OD.order_id", "=", "O.order_id")
                         .join("product as P", "P.product_id", "=", "OD.product_id")
                         .select([RAW("if(count(P.product_id)=sum(if(P.product_current_stock>=OD.order_quantity,1,0)),1,0) as exist")])
                         .where("O.order_id", id_).groupBy("O.order_id").first(), "exist")
            if loose_eq(exist, 0):
                return {"msg": "The product is out of stock, Could not Change status to delivered", "status": "1"}
            return {"msg": "Would You like to change the status of this Order to Delivered", "status": "0"}
        return {"msg": "The Order have already been Delivered", "status": "1"}
    return None


def page_action_button_confirm(controller, page, id_):
    id_ = arr(explode("_", id_), 1)
    p = to_str(page)
    simple = {"production_note": ("production_note", "production_note_id", "production_note_status"),
              "purchase_order": ("purchase_order", "purchase_order_id", "purchase_order_status"),
              "issuing_detail_all": ("issuing_note", "issuing_note_id", "issuing_note_status"),
              "order": ("order", "order_id", "order_status")}
    if p in simple:
        table, key, column = simple[p]
        if loose_eq(_status_of(table, key, id_, column), 0):
            qb.table(table).where(key, id_).update({column: 1})
            return {"success": "Issued"}
        return None
    if p == "requisition_note":
        note = qb.table("production_note as PN").where("PN.production_note_id", id_).first()
        if loose_eq(prop(note, "component_issued"), 0):
            qb.table("production_note").where("production_note_id", note["production_note_id"]).update({"component_issued": 1})
            return {"success": "Issued"}
    return None


def get_page_env(controller, page):
    row = qb.table("field_side_bar").select("add_button", "edit_button", "delete_button", "excel", "pdf") \
        .where("controller", controller).where("url", page).first()
    if loose_eq(controller, "executive") and loose_eq(page, "menu"):
        if row is None:
            raise PhpFatal('Attempt to assign property "add_button" on null', "Error")
        flag = _view_order_flag()
        row["add_button"] = flag
        row["edit_button"] = flag
        row["delete_button"] = flag
    return row


def download_pdf(controller, page, id_):
    ev = explode("_", id_)
    order = qb.table("table_order as TO").where("TO.table_order_id", arr(ev, 1)).first()
    data = PhpArray()
    data["table_order_no"] = prop(order, "table_order_no")
    if loose_eq(page, "kitchen_order_ticket"):
        fld = [RAW("'' as abc_index"), "TO.total_quantity", "TO.ordering_date", "TO.total", "TO.kot_status",
               "ST.serving_table_name",
               RAW("group_concat(concat(TOD.item_name,' <b>Q[',TOD.quantity,']</b>') separator'<br>') as item_detail"),
               "B.bill_no", RAW("'' as download")]
        query = qb.table("table_order as TO").join("table_order_detail as TOD", "TOD.table_order_id", "=", "TO.table_order_id") \
            .join("serving_table as ST", "ST.serving_table_id", "=", "TO.serving_table_id") \
            .join("bill as B", "B.bill_id", "=", "TO.bill_id").select(fld).where("TO.create_bill", 0) \
            .groupBy("TO.table_order_id").orderBy("ordering_date", "DESC").orderBy("B.bill_no", "ASC") \
            .orderBy("table_order_no", "DESC")
        data["table_header"] = ["S.No.", "Code", "UNI Id", "Name", "Contact NO", "Institute", "University", "Payment Status",
                                "Attendance Sign", "Certificate No", "Receiving Sign"]
        data["table_data"] = query.get()
    file_name = to_str(data["table_order_no"]) + "_" + str(random.randint(0, 99999)) + ".pdf"
    return {"success": "data updated", "url": app_url() + "/storage/pdf1/" + file_name, "data": data}


def order_details(controller, page, order_id):
    return qb.table("orders as o").leftJoin("drivers as d", "o.driver_id", "=", "d.id") \
        .leftJoin("order_items as oi", "o.order_id", "=", "oi.order_id") \
        .leftJoin("customer_address as ca", "ca.customer_address_id", "=", "ca.customer_address_id") \
        .leftJoin("customers as c", "c.customer_id", "=", "ca.customer_id") \
        .select("o.order_id as abc_index", "c.customer_name as customer_name", "c.customer_mobile_no as  mobile",
                RAW("CASE o.isReady WHEN '1' THEN 'Ready' WHEN '0' THEN 'Not Ready' ELSE 'Unknown' END as isReady"),
                RAW("CASE o.is_confirmed WHEN '1' THEN 'Confirmed' WHEN '0' THEN 'Not Confirmed' ELSE 'Unknown' END as is_confirmed"),
                "ca.customer_address as address", RAW("CONCAT(d.first_name, ' ', d.last_name) as driver_name"),
                "o.driver_id", "o.total", "o.status", "o.tax", "o.grand_total", "o.created_at") \
        .groupBy("o.order_id").where("o.order_id", order_id).orderBy("o.order_id", "desc").first()


def now_text() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


def request_root() -> str:
    lreq = current_request()
    return lreq.root if lreq is not None else ""
