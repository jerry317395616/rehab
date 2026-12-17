"""Permission-scoped selling prices with serialized effective-date changes."""

import frappe
from frappe.utils import getdate, today, add_days

from rehab import charge_access as A
from rehab.charge_catalog_api import item, mark_managed

PRICE_FIELDS = (
    "item_code",
    "price_list",
    "uom",
    "currency",
    "price_list_rate",
    "valid_from",
    "valid_upto",
    "note",
)


def day(value, default=None):
    try:
        result = getdate(value or default)
    except ValueError, TypeError:
        A.fail("日期格式无效。")
    if not result:
        A.fail("请填写日期。")
    return str(result)


def selling_list(name):
    # Selection permission is sufficient for a linked master; detailed price
    # reading and mutations still require Item Price permissions below.
    A.validate_link("Price List", name, "Item Price", "price_list")
    doc = frappe.get_doc("Price List", name)
    if not doc.enabled or not doc.selling:
        A.fail("请选择启用的销售价目表。")
    return doc


def base_conditions(item_code):
    return {
        "item_code": item_code,
        "selling": 1,
        "customer": ["is", "not set"],
        "supplier": ["is", "not set"],
        "batch_no": ["is", "not set"],
    }


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_price_options(field, keyword="", item_code=None):
    A.staff()
    if not (A.can("Item Price", "read") or A.can("Item Price", "create")):
        A.fail("没有价格权限。", frappe.PermissionError)
    if field == "price_list":
        rows = A.link_options("Price List", keyword, "Item Price", "price_list")
        # Do not project currency or other ungranted master fields.
        rows = [
            row
            for row in rows
            if frappe.db.get_value("Price List", row["value"], "enabled")
            and frappe.db.get_value("Price List", row["value"], "selling")
        ]
        return A.no_store(rows)
    if field == "uom" and item_code:
        doc = item(item_code)
        keyword = A.text(keyword, 120, empty=True).casefold()
        choices = sorted({row.uom for row in doc.uoms} | {doc.stock_uom})
        return A.no_store(
            [
                row
                for unit in choices
                if keyword in unit.casefold()
                for row in A.link_options("UOM", unit, "Item Price", "uom", exact=True)
            ]
        )
    A.fail("价格选项类型无效。")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_prices(item_code, current=1, page_size=20):
    item(item_code)
    A.require("Item Price", "read")
    readable = A.fields("Item Price", PRICE_FIELDS)
    filters = base_conditions(item_code)
    rows = A.query(
        "Item Price",
        fields=["name", "modified", *readable],
        filters=filters,
        order_by="modified desc,name",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
    )
    for row in rows:
        doc = frappe.get_lazy_doc("Item Price", row.name)
        writable = A.can("Item Price", "write", doc)
        row["can_edit"] = writable and bool(row.get("valid_from") and str(row.valid_from) > today())
        row["can_change"] = writable and (
            not row.get("valid_upto") or str(row.valid_upto) > today()
        )
    counts = A.query(
        "Item Price",
        fields=[{"COUNT": "name", "as": "total"}],
        filters=filters,
        limit=1,
        order_by=None,
    )
    return A.no_store(
        {
            "data": rows,
            "total": int(counts[0].total) if counts else 0,
            "success": True,
            "read_fields": readable,
        }
    )


def current_prices(items, price_list, on_date=None, lock=False, *, diagnostics=False):
    A.require("Item Price", "read")
    required = {
        "item_code",
        "price_list",
        "uom",
        "currency",
        "price_list_rate",
        "valid_from",
        "valid_upto",
    }
    if not required.issubset(A.fields("Item Price", PRICE_FIELDS)):
        A.fail("缺少价格字段查看权限。", frappe.PermissionError)
    if any("stock_uom" not in row for row in items):
        A.fail("缺少计价单位查看权限。", frappe.PermissionError)
    selling_list(price_list)
    on = day(on_date, today())
    if not items:
        return {}
    conditions = base_conditions(["in", [row.name for row in items]]) | {"price_list": price_list}
    rows = A.query(
        "Item Price", fields=["name", *required], filters=conditions, limit=None, for_update=lock
    )
    result = {}
    by_code = {}
    for row in rows:
        by_code.setdefault(row.item_code, []).append(row)
    for doc in items:
        records = by_code.get(doc.name, [])
        valid = [
            row
            for row in records
            if row.uom == doc.stock_uom
            and (not row.valid_from or str(row.valid_from) <= on)
            and (not row.valid_upto or str(row.valid_upto) >= on)
        ]
        result[doc.name] = (
            {"status": "ambiguous"}
            if len(valid) > 1
            else {
                "status": "priced",
                "amount": valid[0].price_list_rate,
                "currency": valid[0].currency,
                "uom": valid[0].uom,
                "name": valid[0].name,
            }
            if valid
            else {"status": "missing"}
        )
        if diagnostics:
            result[doc.name].update(price_period(records, valid, doc.stock_uom, on))
    return result


def price_period(records, valid, unit, on):
    if len(valid) > 1:
        return {"period": "conflict"}
    if valid:
        row = valid[0]
        return dict(
            period="expiring"
            if row.valid_upto and str(row.valid_upto) <= str(add_days(on, 30))
            else "active",
            valid_from=row.valid_from,
            valid_upto=row.valid_upto,
        )
    applicable = [r for r in records if r.uom == unit]
    upcoming = min(
        (str(x.valid_from) for x in applicable if x.valid_from and str(x.valid_from) > on),
        default=None,
    )
    ended = max(
        (str(x.valid_upto) for x in applicable if x.valid_upto and str(x.valid_upto) < on),
        default=None,
    )
    return dict(
        period="gap"
        if upcoming and ended
        else "future"
        if upcoming
        else "expired"
        if ended
        else "unit"
        if records
        else "missing",
        next_start=upcoming,
        last_end=ended,
    )


def validate_price(doc, method=None):
    if not frappe.db.get_value("Item", doc.item_code, "rehab_charge_managed"):
        return
    frappe.db.get_value("Item", doc.item_code, "name", for_update=True)
    if not doc.selling or doc.customer or doc.supplier or doc.batch_no:
        return  # Party-specific/native purchasing prices retain native rules.
    A.number(doc.price_list_rate)
    start, end = day(doc.valid_from, "1900-01-01"), day(doc.valid_upto, "9999-12-31")
    if end < start:
        A.fail("价格截止日期不能早于生效日期。")
    candidates = frappe.qb.get_query(
        "Item Price",
        filters=base_conditions(doc.item_code) | {"price_list": doc.price_list, "uom": doc.uom},
        fields=["name", "valid_from", "valid_upto"],
        ignore_permissions=True,
        for_update=True,
    ).run(as_dict=True)
    if any(
        row.name != doc.name
        and (str(row.valid_from or "1900-01-01") <= end)
        and (str(row.valid_upto or "9999-12-31") >= start)
        for row in candidates
    ):
        A.fail("相同收费项目、价目表和单位存在重叠的价格有效期，请核实后再保存。")


def price_values(values, doc):
    allowed = set(A.fields("Item Price", PRICE_FIELDS, "write")) - {"currency"}
    values = A.payload(values, allowed)
    if (
        not all(values.get(field) for field in ("price_list", "uom"))
        or "price_list_rate" not in values
    ):
        A.fail("请填写价目表、计价单位和价格。")
    selling_list(values["price_list"])
    A.validate_link("UOM", values["uom"], "Item Price", "uom")
    units = {row.uom for row in doc.uoms} | {doc.stock_uom}
    if values["uom"] not in units:
        A.fail("计价单位不属于此收费项目。")
    if values.get("item_code", doc.name) != doc.name:
        A.fail("价格不能更换收费项目。")
    values["item_code"] = doc.name
    values["price_list_rate"] = str(A.number(values["price_list_rate"]))
    values["valid_from"] = day(values.get("valid_from"), today())
    values["valid_upto"] = day(values["valid_upto"]) if values.get("valid_upto") else None
    if "note" in values:
        values["note"] = A.text(values["note"], 2000, empty=True)
    return values


@frappe.whitelist(allow_guest=True, methods=["POST"])
def create_price(data):
    A.require("Item Price", "create")
    data = A.payload(data, {"item_code", "values"})
    source = item(data.get("item_code"), lock=True)
    values = price_values(data.get("values"), source)
    mark_managed(source.name)
    doc = frappe.get_doc({"doctype": "Item Price", **values})
    doc.insert()
    A.audit(doc, "新增收费价格")
    return A.no_store({"name": doc.name, "modified": str(doc.modified)})


def checked_price(data):
    doc = A.checked("Item Price", data.get("name"), "write")
    source = item(doc.item_code, lock=True)
    doc = A.checked("Item Price", doc.name, "write", True)
    if doc.customer or doc.supplier or doc.batch_no or not doc.selling:
        A.fail("此价格不属于标准销售价格。", frappe.PermissionError)
    A.version(doc, data.get("modified"))
    return doc, source


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_price(data):
    data = A.payload(data, {"name", "modified", "values"})
    doc, source = checked_price(data)
    values = price_values(data.get("values"), source)
    if str(doc.valid_from or "1900-01-01") <= today():
        A.fail("已生效价格请通过调价新增有效期记录，保留历史价格。")
    mark_managed(source.name)
    doc.update(values)
    doc.save()
    A.audit(doc, "维护尚未生效的收费价格")
    return A.no_store({"name": doc.name})


@frappe.whitelist(allow_guest=True, methods=["POST"])
def change_price(data):
    data = A.payload(data, {"name", "modified", "rate", "valid_from", "reason", "confirm_name"})
    A.require("Item Price", "create")
    old, source = checked_price(data)
    if data.get("confirm_name") != source.name:
        A.fail("请输入完整收费编码以确认调价。")
    reason = A.text(data.get("reason"), 2000)
    start = day(data.get("valid_from"))
    if (
        start < today()
        or start <= str(old.valid_from or "1900-01-01")
        or (old.valid_upto and start > str(old.valid_upto))
    ):
        A.fail("新价格须从原价格有效期间内的后续日期开始，且不能追溯调价。")
    if not {"price_list_rate", "valid_from", "valid_upto"}.issubset(
        A.fields("Item Price", PRICE_FIELDS, "write")
    ):
        A.fail("缺少价格及有效期修改权限。", frappe.PermissionError)
    rate = str(A.number(data.get("rate")))
    prior_end = old.valid_upto
    mark_managed(source.name)
    old.valid_upto = add_days(start, -1)
    old.save()
    new = frappe.get_doc(
        {
            "doctype": "Item Price",
            "item_code": old.item_code,
            "price_list": old.price_list,
            "uom": old.uom,
            "price_list_rate": rate,
            "valid_from": start,
            "valid_upto": prior_end,
            "note": reason,
        }
    )
    new.insert()
    A.audit(old, "调价并保留原价格", reason)
    A.audit(new, "新增调价记录", reason)
    return A.no_store({"name": new.name})


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_item_prices(item_codes, price_list, on_date=None):
    import json

    if isinstance(item_codes, str):
        try:
            item_codes = json.loads(item_codes)
        except ValueError, TypeError:
            A.fail("收费项目列表格式无效。")
    if not isinstance(item_codes, list) or len(item_codes) > 100:
        A.fail("一次最多查询 100 个收费项目价格。")
    if "stock_uom" not in A.fields("Item", ["stock_uom"]):
        A.fail("缺少计价单位查看权限。", frappe.PermissionError)
    items = [item(code) for code in dict.fromkeys(A.text(code) for code in item_codes)]
    return A.no_store(
        current_prices(
            [frappe._dict(name=doc.name, stock_uom=doc.stock_uom) for doc in items],
            price_list,
            on_date,
        )
    )
