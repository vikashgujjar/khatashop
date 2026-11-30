"""App\\Models\\Dropdown of the old Laravel app: the option lists of every staff form and filter.

Each function returns a PhpArray (key => label) built exactly like the PHP one, including its quirks:
  * the state / city lists ignore which field they depend on (a PHP condition that is always true)
  * employee_id, guest_id, privilege_card_id, leave_type_id ... ignore the search value
  * lists without a default entry fail ("Undefined variable $option") when the query finds nothing
"""
from __future__ import annotations

import calendar

from ..utils import now
from . import qb
from .parray import PhpArray, auth_attr
from .php import PhpError, empty, to_str


def _undefined(option):
    if option is None:
        raise PhpError("Undefined variable $option")
    return option


def _from(rows, key, label, start: PhpArray | None = None) -> PhpArray | None:
    option = start
    for v in rows:
        if option is None:
            option = PhpArray()
        option[v[key]] = label(v) if callable(label) else v[label]
    return option


def fixed(*pairs) -> PhpArray:
    out = PhpArray()
    for pair in pairs:
        if isinstance(pair, tuple):
            out[pair[0]] = pair[1]
        else:
            out.append(pair)
    return out


def get_dropdown(param1="", selected="", value="", field_id=""):
    p = param1
    feedback = {"choice_of_menu", "service", "food_quality", "courtesys", "atmosphere", "decor", "ambience", "cleanliness",
                "word_of_mouth", "newspaper", "by_email", "local_recommendation", "room", "general_appearance",
                "sugar_n_spice", "zafran", "spa_health_club", "lounge", "mm_banquet_hall", "star", "sensation", "dream",
                "swimming_pool", "update_on_events_and_promotion"}
    if p == "admission_current_session":
        return fixed(("", "Select"), ("1", "Yes"), ("0", "No"))
    if p == "select_restaurant":
        return fixed(("", "Select"), ("kailash-parvatam", "kailash Parvatam"), ("ogi-kailash-parbat", "Ogi kailash Parvatam"))
    if p == "revision":
        return _from(qb.table("menu_revision as MC").get(), "menu_revision_id", "revision_name",
                     fixed(("", "Select Revision")))
    if p == "admission_current_sem":
        return fixed(("", "Select"), ("1", "ODD"), ("0", "EVEN"))
    if p == "status_order":
        return fixed(("", "Select Order Status"), ("created", "Created"), ("delivered", "Delivered"),
                     ("outfordelivery", "Out for delivery"), ("accepted", "Accepted"), ("prepared", "Prepared"),
                     ("pending", "Pending"), ("preparing", "Preparing"))
    if p == "payment_status1":
        return fixed(("", "Select Payment Status"), ("0", "Failure"), ("1", "Paid"), ("2", "Pending"), ("3", "Cancelled"))
    if p == "showhide":
        return fixed(("1", "Show"), ("0", "Hide"))
    if p == "template_id":
        return _from(qb.table("notification_templates as PC").get(), "id", "title", fixed(("", "Select Template")))
    if p == "veg":
        return fixed(("", "Select"), ("1", "VEG"), ("0", "NON VEG"))
    if p in ("customer_id", "select_customer"):
        return _from(qb.table("customer as C").get(), "customer_id", "customer_name", fixed(("", "Select Customer")))
    if p in ("vendor_id", "select_vendor"):
        rows = qb.table("vendor as V").where("V.company_detail_id", auth_attr("company_detail_id")).get()
        return _from(rows, "vendor_id", "vendor_name", fixed(("", "Select Vendor")))
    if p == "guest_type_id_option":
        return _from(qb.table("guest_type as GT").get(), "guest_type_id", "guest_type", fixed(("", "Select Guest Type")))
    if p == "employee_id":
        rows = qb.table("aspirant_registration as AR").orderBy("AR.aspirant_registration_id", "desc").limit(20).get()
        return _from(rows, "aspirant_registration_id", lambda v: to_str(v["name"]) + " (" + to_str(v["contact_no"]) + ")",
                     fixed(("", "Select Employee")))
    if p == "guest_id":
        rows = qb.table("guest as G").orderBy("G.guest_id", "desc").limit(20).get()
        return _from(rows, "guest_id", lambda v: to_str(v["name"]) + " (" + to_str(v["contact_no"]) + ")",
                     fixed(("", "Select Guest")))
    if p == "privilege_card_id":
        return _from(qb.table("privilege_card as PC").get(), "privilege_card_id", "privilege_card_name",
                     fixed(("", "Select Privilege Card")))
    if p == "leave_type_id":
        return _from(qb.table("leave_type as LT").get(), "leave_type_id", "leave_type_name", fixed(("", "Select Leave Type")))
    if p == "option_table":
        return fixed(("", "Select Option Table"), ("country", "country"), ("state", "state"), ("city", "city"))
    if p == "programme_type":
        rows = qb.table("academic_programme as P").groupBy("P.programme_type").orderBy("P.programme_type").get()
        return _from(rows, "programme_type", "programme_type", fixed(("", "Select Programme Type")))
    if p == "programme_id_list":
        option = fixed(("", "Select Course Group"))
        if field_id == "programme_type":
            rows = qb.table("academic_programme as P").where("P.programme_type", value).orderBy("P.programme_name").get()
            _from(rows, "programme_id", "programme_name", option)
            option.pop("", None)
        return option
    if p == "specialization_id":
        option = fixed(("", "Select specialization"))
        if field_id == "programme_id":
            rows = qb.table("academic_specialization as SP").where("SP.programme_id", value).orderBy("SP.specialization_name").get()
            _from(rows, "specialization_id", "specialization_name", option)
            option.pop("", None)
        return option
    if p == "set_as_default":
        return fixed(("", "Select"), ("1", "Yes"), ("0", "No"))
    if p in ("country", "vendor_country", "country_id_option"):
        option = fixed(("", "Select Country"))
        if field_id in ("", None):
            _from(qb.table("countries").get(), "country", "country", option)
        return option
    if p == "source_type_id":
        option = fixed(("", "Select Source Type"))
        if field_id in ("", None):
            _from(qb.table("source_type").get(), "source_type_id", "source_type", option)
        return option
    if p == "guest_type_id":
        option = fixed(("", "Select Guest Type"))
        if field_id in ("", None):
            _from(qb.table("guest_type").get(), "guest_type_id", "guest_type", option)
        return option
    if p == "year_list_option":
        option = fixed(("0", "Select Year"))
        for year in range(2010, int(now().strftime("%Y")) + 1):
            option[year] = year
        return option
    if p == "month_list_option":
        option = fixed(("0", "Select Month"))
        for i in range(1, 13):
            option[calendar.month_name[i]] = calendar.month_name[i]
        return option
    if p == "month":
        option = fixed(("0", "Select Month"))
        for i in range(1, 13):
            option[i] = calendar.month_name[i]
        return option
    if p in ("state", "vendor_state", "state_id_option"):
        rows = qb.table("states as S").join("countries as C", "C.country_id", "=", "S.country_id") \
            .where("C.country", value).orderBy("S.state").get()
        return _from(rows, "state", "state", fixed(("", "Select State")))
    if p in ("city", "vendor_city", "city_id_option"):
        rows = qb.table("cities as C").join("states as S", "S.state_id", "=", "C.state_id") \
            .where("S.state", value).orderBy("C.city").get()
        return _from(rows, "city", "city", fixed(("", "Select City")))
    if p == "gender":
        return fixed(("", "Select Gender"), ("Male", "Male"), ("Female", "Female"), ("Other", "Other"))
    if p == "active":
        return fixed(("1", "Yes"), ("2", "No"))
    if p == "status":
        return fixed(("", "Select"), ("1", "Active"), ("0", "Inactive"))
    if p == "status_booking":
        return fixed(("", "Select"), ("pending", "Pending"), ("confirmed", "Confirmed"), ("cancelled", "Cancelled"))
    if p in ("procurement_status", "payment_status", "issuing_status"):
        return fixed(("", "Select Action"), ("0", "In_Process"), ("1", "Complete"))
    if p in feedback:
        return fixed(("", "Select"), ("1", "NIL"), ("2", "EXCELLENT"), ("3", "GOOD"), "FAIR")
    if p == "qualification":
        return fixed(("", "Select Qualification"), ("10th", "10th"), ("12th", "12th"), ("Graduate", "Graduate"))
    if p == "menu_category_id":
        rows = qb.table("menu_category as MC").where("MC.company_detail_id", auth_attr("company_detail_id")) \
            .orderBy("MC.menu_category_name").get()
        return _from(rows, "menu_category_id", "menu_category_name", fixed(("", "Select Category")))
    if p == "item_id":
        rows = qb.table("menu as M").join("menu_category as MC", "M.menu_category_id", "=", "MC.menu_category_id") \
            .where("MC.company_detail_id", auth_attr("company_detail_id")).where("active", 1).get()
        return _from(rows, "item_id", "item_name", fixed(("", "Select Menu Item")))
    if p == "ingredient_category_id":
        rows = qb.table("ingredient_category as IC").where("IC.company_detail_id", auth_attr("company_detail_id")).get()
        return _from(rows, "ingredient_category_id", "ingredient_category_name", fixed(("", "Select Category")))
    if p == "billing_counter":
        return _from(qb.table("aspirant_registration as PM").get(), "aspirant_registration_id", "name",
                     fixed(("", "Select Billing Counter")))
    if p == "payment_mode_id":
        rows = qb.table("bill_payment_mode as PM").where("PM.company_detail_id", auth_attr("company_detail_id")) \
            .orderBy("order").get()
        return _undefined(_from(rows, "payment_mode_id", "payment_mode"))
    if p == "service_mode_id":
        rows = qb.table("bill_service_mode as SM").where("SM.company_detail_id", auth_attr("company_detail_id")).get()
        return _from(rows, "service_mode_id", "service_mode", PhpArray())
    if p == "payment_mode":
        return fixed(("", "Select"), ("NEFT", "NEFT"), ("RTGS", "RTGS"), ("IMPS", "IMPS"), ("Cheque", "Cheque"))
    if p == "event_list":
        rows = qb.table("event as E").join("event_category as EC", "EC.event_category_id", "=", "E.event_category_id").get()
        return _from(rows, "event_id", lambda v: to_str(v["event_name"]) + " [" + to_str(v["event_category_name"]) + "]",
                     fixed(("", "Select Event")))
    if p == "event_type_id":
        return _from(qb.table("event_type as ET").get(), "event_type_id", "event_type", fixed(("", "Select Event Type")))
    if p == "adv_source_name_id":
        return _from(qb.table("adv_source_name as ASN").get(), "adv_source_name_id", "adv_source_name",
                     fixed(("", "Select Advance Source ")))
    if p == "premises_id":
        return _from(qb.table("premises as P").get(), "premises_id", "premises_name", fixed(("", "Select Premises")))
    if p == "specialization_id_list":
        option = fixed(("", "Select specialization"))
        if field_id == "programme_id_list":
            ids = to_str(value).split(",")
            rows = qb.table("academic_specialization as SP").whereIn("SP.programme_id", ids) \
                .orderBy("SP.specialization_name").get()
            _from(rows, "specialization_id", "specialization_name", option)
            option.pop("", None)
        return option
    if p in ("selected_event_id", "event_participant_list", "event_accompanist_list"):
        university = auth_attr("aiu_university_id")
        if p == "selected_event_id":
            rows = qb.table("event_assignment as EA").join("event as E", "E.event_id", "=", "EA.event_id") \
                .join("event_category as EC", "EC.event_category_id", "=", "E.event_category_id") \
                .where("EA.aiu_university_id", university).get()
            return _undefined(_from(rows, "event_id",
                                    lambda v: to_str(v["event_name"]) + " [" + to_str(v["event_category_name"]) + "]"))
        flag = "TS.is_participant" if p == "event_participant_list" else "TS.is_accompanist"
        rows = qb.table("reg_team_student as TS").where("TS.aiu_university_id", university).where(flag, 1).get()
        return _undefined(_from(rows, "member_id",
                                lambda v: to_str(v["name"]) + " [" + to_str(v["member_contact_number"]) + "]"))
    return fixed(("", "Select"))
