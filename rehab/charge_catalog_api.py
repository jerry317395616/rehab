"""Service Item catalogue; never treats a missing price as a free service."""

import frappe

from rehab import charge_access as A
from rehab.charge_item_codes import EXTERNAL_CODES, next_code

EDIT_FIELDS = ("item_name", "item_group", "description", "disabled", *EXTERNAL_CODES)
CREATE_FIELDS = (*EDIT_FIELDS, "stock_uom")
ITEM_FIELDS = ("item_code", *CREATE_FIELDS)
SERVICE = {"is_stock_item": 0, "is_sales_item": 1, "is_fixed_asset": 0}


def item(name, right="read", lock=False):
    doc = A.checked("Item", name, right, lock)
    if doc.is_stock_item or doc.is_fixed_asset or not doc.is_sales_item:
        A.fail("此记录不属于收费服务项目。", frappe.PermissionError)
    return doc


def mark_managed(name):
    # Derived authority marker: price/configuration maintenance owns financial
    # data; later clinical description saves must not overwrite these masters.
    frappe.db.set_value("Item", name, "rehab_charge_managed", 1, update_modified=False)
    frappe.clear_document_cache("Item", name)


def options_for(doctype, names, writable=None):
    return {
        "can_" + right: A.can(doctype, right) for right in ("read", "create", "write", "delete")
    } | {
        "read_fields": A.fields(doctype, names),
        "write_fields": A.fields(doctype, writable if writable is not None else names, "write"),
    }


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    A.staff()
    from rehab.charge_price_api import PRICE_FIELDS

    return A.no_store(
        {
            "workspace": True,
            "site_date": frappe.utils.today(),
            "can_export": A.can("Item", "export"),
            "can_bind": A.can("Rehab Order Item", "write")
            and A.can("Rehab Order Item", "read")
            and bool(A.fields("Rehab Order Item", ["charge_items"], "write")),
            "can_export_price": A.can("Item Price", "export"),
            "item": options_for("Item", ITEM_FIELDS, CREATE_FIELDS),
            "price": options_for("Item Price", PRICE_FIELDS),
            "can_read_groups": A.can("Item Group", "read"),
            "can_read_therapies": A.can("Therapy Type", "read"),
            "can_read_schemes": A.can("Rehab Charge Scheme", "read"),
            "can_read_order_items": A.can("Rehab Order Item", "read"),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_groups():
    if not A.can("Item Group", "read"):
        return A.no_store({"nodes": []})
    return A.no_store(
        {
            "nodes": A.query(
                "Item Group",
                fields=["name", "parent_item_group", "is_group"],
                order_by="name",
                limit=None,
            )
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_options(field, keyword="", item_code=None):
    A.staff()
    if not (A.can("Item", "read") or A.can("Item", "create")):
        A.fail("没有收费项目权限。", frappe.PermissionError)
    allowed = {"item_group": "Item Group", "stock_uom": "UOM"}
    if field not in allowed or field not in set(A.fields("Item", ITEM_FIELDS)) | set(
        A.fields("Item", ITEM_FIELDS, "write")
    ):
        A.fail("无权查询此字段。", frappe.PermissionError)
    if item_code:
        item(item_code)
    return A.no_store(A.link_options(allowed[field], keyword, "Item", field))


def _filter_items(keyword, item_group, disabled, sort_field, sort_order):
    A.require("Item", "read")
    readable = A.fields("Item", ITEM_FIELDS)
    selected = ["name", "modified", *readable]
    if sort_field not in selected or sort_order not in ("ascend", "descend"):
        A.fail("排序参数无效。")
    filters = dict(SERVICE)
    if item_group:
        if "item_group" not in readable:
            A.fail("无权按项目组查询。", frappe.PermissionError)
        A.validate_link("Item Group", item_group, "Item", "item_group")
        group = frappe.get_doc("Item Group", item_group)
        # Only permitted Items are projected, including when a parent group's
        # descendants are used as a filter. Hidden group labels are not returned.
        groups = frappe.get_all(
            "Item Group", filters={"lft": [">=", group.lft], "rgt": ["<=", group.rgt]}, pluck="name"
        )
        filters["item_group"] = ["in", groups]
    if disabled not in (None, ""):
        if "disabled" not in readable:
            A.fail("无权按状态查询。", frappe.PermissionError)
        filters["disabled"] = A.integer(disabled, 0, 1)
    condition = {"filters": filters}
    if keyword:
        pattern = A.like(keyword, maximum=140)
        condition["or_filters"] = {
            field: ["like", pattern]
            for field in ("name", "item_name", *EXTERNAL_CODES)
            if field in selected
        }
    return selected, condition


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_items(
    current=1,
    page_size=20,
    keyword="",
    item_group="",
    disabled=None,
    price_list=None,
    on_date=None,
    sort_field="modified",
    sort_order="descend",
    workspace=0,
    focus="all",
):
    if workspace in (1, "1", True):
        from rehab.charge_workspace import listing

        return listing(
            current,
            page_size,
            keyword,
            item_group,
            disabled,
            price_list,
            on_date,
            sort_field,
            sort_order,
            focus,
        )
    selected, condition = _filter_items(keyword, item_group, disabled, sort_field, sort_order)
    rows = A.query(
        "Item",
        fields=selected,
        order_by=f"{sort_field} {'asc' if sort_order == 'ascend' else 'desc'},name asc",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
        **condition,
    )
    for row in rows:
        doc = frappe.get_lazy_doc("Item", row.name)
        row.update(can_edit=A.can("Item", "write", doc), can_delete=A.can("Item", "delete", doc))
    if price_list:
        from rehab.charge_price_api import current_prices

        prices = current_prices(rows, price_list, on_date)
        for row in rows:
            row["price"] = prices.get(row.name)
    counts = A.query(
        "Item", fields=[{"COUNT": "name", "as": "total"}], order_by=None, limit=1, **condition
    )
    return A.no_store(
        {"data": rows, "total": int(counts[0].total) if counts else 0, "success": True}
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_item(item_code):
    doc = item(item_code)
    editable = A.can("Item", "write", doc)
    deletable = A.can("Item", "delete", doc)
    readable = A.fields("Item", ITEM_FIELDS)
    doc.apply_fieldlevel_read_permissions()
    return A.no_store(
        {
            "item": {field: doc.get(field) for field in ["name", "modified", *readable]},
            "read_fields": readable,
            "write_fields": A.fields("Item", EDIT_FIELDS, "write") if editable else [],
            "can_edit": editable,
            "can_delete": deletable,
            "delete_blocked": deletable and A.linked(doc),
        }
    )


def values_of(values, creating=False):
    allowed = set(A.fields("Item", CREATE_FIELDS if creating else EDIT_FIELDS, "write"))
    if creating and isinstance(values, dict) and "item_code" in values:
        A.fail("收费编码由系统自动生成，请刷新页面后重新保存。")
    values = A.payload(values, allowed)
    if not values:
        A.fail("请填写收费项目资料。")
    if "disabled" in values:
        values["disabled"] = A.switch(values["disabled"])
    if "item_name" in values:
        values["item_name"] = A.text(values["item_name"])
    for field in EXTERNAL_CODES:
        if field in values:
            values[field] = A.text(values[field], empty=True)
    if creating and not all(
        values.get(field) for field in ("item_name", "item_group", "stock_uom")
    ):
        A.fail("请填写收费项目名称、项目组和计价单位。")
    for field, doctype in (("item_group", "Item Group"), ("stock_uom", "UOM")):
        if field in values:
            values[field] = A.validate_link(doctype, values[field], "Item", field)
    if "description" in values:
        value = values["description"]
        if not isinstance(value, str) or len(value) > 10000:
            A.fail("项目说明过长或无效。")
        from frappe.utils import sanitize_html

        values["description"] = sanitize_html(value)
    return values


@frappe.whitelist(allow_guest=True, methods=["POST"])
def create_item(data):
    data = A.payload(data, {"values"})
    for attempt in range(3):
        A.require("Item", "create")
        doc = frappe.new_doc("Item")
        doc.update(values_of(data.get("values"), True) | SERVICE)
        may_restart = not frappe.db.transaction_writes
        try:
            doc.item_code = next_code(doc)
            break
        except frappe.QueryDeadlockError:
            # A competing commit can invalidate MariaDB's snapshot at the series
            # lock. Recheck permissions and inputs in a fresh transaction.
            if not may_restart or attempt == 2:
                raise
            frappe.db.rollback()
    doc.insert(set_name=doc.item_code)
    mark_managed(doc.name)
    A.audit(doc, "新增康复收费项目")
    return A.no_store({"name": doc.name, "modified": str(doc.modified)})


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_item(data):
    data = A.payload(data, {"item_code", "modified", "values", "confirm_name"})
    doc = item(data.get("item_code"), "write", True)
    A.version(doc, data.get("modified"))
    values = values_of(data.get("values"))
    if (
        "disabled" in values
        and values["disabled"] != doc.disabled
        and data.get("confirm_name") != doc.name
    ):
        A.fail("变更启用状态须确认完整收费编码。")
    status_change = "disabled" in values and bool(values["disabled"]) != bool(doc.disabled)
    if status_change and values["disabled"]:
        from rehab.charge_workspace import assert_can_disable

        assert_can_disable(doc.name)
    doc.update(values)
    doc.save()
    mark_managed(doc.name)
    A.audit(
        doc,
        ("停用收费项目" if doc.disabled else "启用收费项目")
        if status_change
        else "维护康复收费项目",
        ", ".join(sorted(values)),
    )
    return A.no_store({"name": doc.name, "modified": str(doc.modified)})


@frappe.whitelist(allow_guest=True, methods=["POST"])
def delete_item(data):
    data = A.payload(data, {"item_code", "modified", "confirm_name"})
    doc = item(data.get("item_code"), "delete", True)
    A.version(doc, data.get("modified"))
    if data.get("confirm_name") != doc.name:
        A.fail("请输入完整收费编码以确认删除。")
    if A.linked(doc):
        A.fail("收费项目已被其他记录引用，请使用停用操作。")
    frappe.delete_doc("Item", doc.name)
    return A.no_store({"name": doc.name})
