"""App\\Models\\Admin of the old Laravel app: the form / filter / side-bar metadata of the staff pages
(tables function_field, function_sort_field, field_side_bar)."""
from __future__ import annotations

from . import m_dropdown, qb
from .parray import PhpArray
from .php import PhpError, arith_operand, arr, explode, isset, loose_eq, prop, to_str

SELECT_TYPES = ("select", "check_box_list", "check_box_list_count", "check_box_list_price", "multiple")


def field(page="", v1="", v2="", param=None, type_="form"):
    from . import m_crud
    v2 = explode("_", v2)
    edit_data = None
    if loose_eq(v2[0], "edit"):
        edit_data = m_crud.get_back_data(page, v2)
    q = qb.table("function_field").where("function", page)
    q = q.where("modal", v2[2]) if len(v2) > 2 else q.where("modal", 1)
    rows = q.orderBy("order").get()
    sort_value, sort_field_id = PhpArray(), PhpArray()
    form_field = None
    for row in rows:
        if type_ != "form":
            continue   # `else if ($type = "table")`: nothing is collected
        if loose_eq(row["field_id"], "NA"):
            continue
        row["value"] = ""
        if not loose_eq(row["relation"], "0"):
            if loose_eq(v2[0], "edit"):
                vll = row["field_id"]
                sort_value[row["relation"]] = prop(edit_data, to_str(vll))
                sort_field_id[row["relation"]] = vll
        if isset(sort_value, row["order"]):
            value = sort_value[row["order"]]
            sort_field = sort_field_id[row["order"]]
        else:
            value, sort_field = "", ""
        if row["type"] in SELECT_TYPES or row["type"] == "searchSelect":
            row["option"] = m_dropdown.get_dropdown(row["field_id"], "", value, sort_field)
        if loose_eq(v2[0], "edit"):
            vll = to_str(row["field_id"])
            if edit_data is not None and isset(edit_data, vll):
                row["value"] = edit_data[vll]
        row["error"] = ""
        if form_field is None:
            form_field = []
        form_field.append(row)
    if form_field is None:
        raise PhpError("Undefined variable $form_field")
    return form_field


def field_search_bar(page):
    rows = qb.table("function_sort_field").where("function", page).orderBy("order").get()
    for k, row in enumerate(rows):
        row["selected"] = ""
        if row["type"] == "select":
            if isset(row, "vvll"):
                row["sizeof"] = len(row["vvll"])
                row["value"] = ",".join(to_str(x) for x in row["vvll"]) if len(row["vvll"]) > 1 else row["vvll"][0]
            else:
                row["value"] = ""
                row["field_id"] = ""
            row["option"] = m_dropdown.get_dropdown(row["sort_field_id"], "", row["value"], row["field_id"])
            for i, key in enumerate(list(row["option"].keys())):
                if loose_eq(i, row["default_value"]):
                    row["selected"] = key
                    if not loose_eq(row["relation"], "0"):
                        for v in explode("_", row["relation"]):
                            if v != "T":
                                target = arith_operand(v, "-") - 1
                                if isinstance(target, float):
                                    target = int(target) if target == int(target) else target
                                if isinstance(target, int) and 0 <= target < len(rows):
                                    rows[target]["field_id"] = row["sort_field_id"]
                                    rows[target].setdefault("vvll", [])
                                    rows[target]["vvll"].append(row["selected"])
        elif row["type"] == "multiple":
            row["option"] = m_dropdown.get_dropdown(row["sort_field_id"], "", prop(row, "value"), prop(row, "field_id"))
        row["error"] = ""
    return rows


def field_side_bar(controller, page):
    data = qb.table("field_side_bar").select("sectionName", "section_id", "controller").where("controller", controller) \
        .groupBy("sectionName", "controller").orderBy("section_order").get()
    for row in data:
        row["sectionData"] = qb.table("field_side_bar").select("title", "url", "fontIcon").where("controller", controller) \
            .where("sectionName", row["sectionName"]).orderBy("order").get()
        for item in row["sectionData"]:
            item["class"] = "active" if loose_eq(item["url"], page) else ""
    return data


SIDE_BAR1_SQL = """select
                                       sectionName  as title, url as link, fontIcon as icon,display_dashboard,
                                       group_concat(title order by `order`) title_list,
                                       group_concat(fontIcon order by `order`) icon_list,
                                       group_concat(display_dashboard order by `order`) display_dashboard_list,
                                       group_concat(url order by `order`) link_list
                                       from field_side_bar where controller ='{controller}'
                                       group by sectionName order by `section_order`
                                """


def field_side_bar1(controller, page):
    data = qb.select(SIDE_BAR1_SQL.replace("{controller}", to_str(controller)))
    for row in data:
        titles = explode(",", row["title_list"])
        links = explode(",", row["link_list"])
        icons = explode(",", row["icon_list"])
        dashboards = explode(",", row["display_dashboard_list"])
        items = []
        for kk, v in enumerate(titles):
            item = {"title": v}
            item["link"] = arr(links, kk)
            item["icon"] = arr(icons, kk)
            item["display_dashboard"] = arr(dashboards, kk)
            items.append(item)
        row["submenuItems"] = items
        if not len(titles) > 1:
            row["isGroupTitle"] = True
    return data


def get_page_info(controller, page):
    return qb.table("field_side_bar").select("*").where("controller", controller).where("url", page).get()


def get_option(page, sort, ID, VL, id_):  # noqa: N803 - PHP names
    if not loose_eq(id_, "TABLE"):
        option = m_dropdown.get_dropdown(id_, "", VL, ID)
        a = None
        for k, v in option.items():
            if a is None:
                a = PhpArray()
            a[k] = v
        if a is None:
            raise PhpError("Undefined variable $a")
        return a
    from . import m_crud
    return m_crud.get_table_data("university", sort, ["aiu_university_id", "aiu_university_name", "zone"], {1: "abc"})


def get_button_info(page):
    rows = qb.table("function_field").select("modal", "function_title").where("function", page) \
        .groupBy("function", "modal").orderBy("modal").get()
    if not rows:
        return None
    out = PhpArray()
    for row in rows:
        out[row["modal"]] = row["function_title"]
    return out
