"""Direct service-item children, governed by their native order-item parent."""

import secrets

import frappe

from rehab import charge_access as A

CHILD = "Rehab Order Item Charge"
FIELDS = ("item_code", "uom", "default_qty", "quantity_mode", "requirement", "enabled")
EDITABLE = tuple(field for field in FIELDS if field != "uom")


def counts(names):
    if not names:
        return {}
    rows = frappe.db.sql(
        """select p.name,p.use_direct_charges,
        count(case when c.enabled=1 then 1 end) as charge_count
        from `tabRehab Order Item` p
        left join `tabRehab Order Item Charge` c on c.parent=p.name
        and c.parenttype='Rehab Order Item' and c.parentfield='charge_items'
        where p.name in %(names)s group by p.name,p.use_direct_charges""",
        {"names": tuple(names)},
        as_dict=True,
    )
    return {row.name: int(row.charge_count) if row.use_direct_charges else None for row in rows}


def rows(doc, field="charge_items"):
    return [
        dict(
            key=row.line_key,
            item_code=row.item_code,
            uom=row.uom,
            default_qty=str(A.number(row.default_qty, True).normalize()),
            quantity_mode=row.quantity_mode,
            requirement=row.requirement,
            enabled=int(row.enabled),
        )
        for row in doc.get(field) or []
    ]


def permissions():
    return {
        "charge_read_fields": A.fields(CHILD, FIELDS, parent="Rehab Order Item"),
        "charge_write_fields": A.fields(CHILD, FIELDS, "write", parent="Rehab Order Item"),
        "can_select_items": A.can("Item", "read"),
        "can_read_prices": A.can("Item Price", "read"),
    }


def present(doc):
    readable = A.fields(CHILD, FIELDS, parent="Rehab Order Item")
    names = [row.item_code for row in doc.charge_items]
    labels = {}
    if (
        names
        and "item_code" in readable
        and A.can("Item", "read")
        and "item_name" in A.fields("Item", ["item_name"])
    ):
        labels = {
            row.name: row.item_name
            for row in A.query(
                "Item",
                fields=["name", "item_name"],
                filters={"name": ["in", names]},
                limit=None,
            )
        }
    return [
        {
            "name": row.name,
            **{field: row.get(field) for field in readable},
            **({"item_name": labels[row.item_code]} if row.item_code in labels else {}),
        }
        for row in doc.charge_items
    ]


def validate(doc, old):
    from rehab.charge_catalog_api import item, mark_managed

    if doc.is_new():
        doc.use_direct_charges = 1
    if old and old.use_direct_charges and not doc.use_direct_charges:
        A.fail("直接收费关联启用后不能切回旧方案模式。")
    if (
        old
        and rows(doc) == rows(old)
        and ([row.name for row in doc.charge_items] == [row.name for row in old.charge_items])
    ):
        return
    if len(doc.get("charge_items") or []) > 100:
        A.fail("每个医嘱项目最多关联 100 个收费项目。")
    if old:
        A.require("Rehab Order Item", "write", old)
    old_rows = {row.name: row for row in old.charge_items} if old else {}
    seen = set()
    for row in doc.charge_items:
        previous = old_rows.get(row.name)
        if not row.is_new() and not previous:
            A.fail("收费明细不属于当前医嘱项目。", frappe.PermissionError)
        if previous and row.line_key != previous.line_key:
            A.fail("收费明细标识不能直接更换。", frappe.PermissionError)
        row.line_key = previous.line_key if previous else secrets.token_hex(12)
        service = item(row.item_code)
        if row.enabled and service.disabled:
            A.fail("启用的关联不能使用已停用的收费项目。")
        if service.name in seen:
            A.fail("同一医嘱项目不能重复关联相同收费项目。")
        seen.add(service.name)
        row.uom = service.stock_uom
        row.default_qty = str(A.number(row.default_qty, True))
        row.enabled = A.switch(int(row.enabled))
        if row.quantity_mode not in ("Fixed", "Actual") or row.requirement not in (
            "Required",
            "Optional",
        ):
            A.fail("收费数量方式或必选属性无效。")
        mark_managed(service.name)
    doc.use_direct_charges = 1


def set_rows(doc, values):
    if "charge_items" not in A.fields("Rehab Order Item", ["charge_items"], "write"):
        A.fail("没有收费关联字段的修改权限。", frappe.PermissionError)
    if not isinstance(values, list) or len(values) > 100:
        A.fail("收费关联须为不超过 100 条的明细列表。")
    writable = set(A.fields(CHILD, EDITABLE, "write", parent="Rehab Order Item"))
    # The complete relation is replaced atomically. Partial child visibility must
    # never delete concealed values or rows through an apparently empty editor.
    if not set(EDITABLE).issubset(writable) or not set(EDITABLE).issubset(
        A.fields(CHILD, EDITABLE, parent="Rehab Order Item")
    ):
        A.fail("缺少收费明细字段修改权限。", frappe.PermissionError)
    old = {row.name: row for row in doc.get("charge_items") or []}
    updated = []
    names = set()
    for value in values:
        value = A.payload(value, writable | {"name"})
        name = value.get("name")
        if name and (name not in old or name in names):
            A.fail("收费明细来源无效或重复。", frappe.PermissionError)
        if name:
            names.add(name)
        previous = old.get(name)
        updated.append(dict(value, line_key=previous.line_key if previous else None))
    doc.set("charge_items", updated)
    doc.use_direct_charges = 1


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_items(keyword=""):
    if not (A.can("Rehab Order Item", "read") or A.can("Rehab Order Item", "create")):
        A.fail("没有医嘱项目权限。", frappe.PermissionError)
    A.require("Item", "read")
    readable = A.fields("Item", ["item_name", "stock_uom"])
    if "stock_uom" not in readable:
        A.fail("缺少收费项目单位查看权限。", frappe.PermissionError)
    result = A.query(
        "Item",
        fields=["name", *readable],
        filters={"is_stock_item": 0, "is_sales_item": 1, "is_fixed_asset": 0, "disabled": 0},
        or_filters={field: ["like", A.like(keyword)] for field in ("name", *readable[:1])},
        order_by="name",
        limit=30,
    )
    return A.no_store(
        [
            {"value": row.name, "label": row.get("item_name") or row.name, "uom": row.stock_uom}
            for row in result
        ]
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_references(item_code, current=1, page_size=20):
    from rehab.charge_catalog_api import item

    item(item_code)
    A.require("Rehab Order Item", "read")
    if "charge_items" not in A.fields("Rehab Order Item", ["charge_items"]) or (
        "item_code" not in A.fields(CHILD, FIELDS, parent="Rehab Order Item")
    ):
        A.fail("没有收费关联查看权限。", frappe.PermissionError)
    names = frappe.get_all(
        CHILD,
        filters={
            "item_code": item_code,
            "parenttype": "Rehab Order Item",
            "parentfield": "charge_items",
        },
        pluck="parent",
    )
    from rehab.charge_order_item import FIELDS as PARENT_FIELDS

    readable = A.fields("Rehab Order Item", [f for f in PARENT_FIELDS if f != "charge_items"])
    filters = {"name": ["in", names]}
    result = (
        A.query(
            "Rehab Order Item",
            fields=["name", *readable],
            filters=filters,
            order_by="name",
            offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
            limit=A.integer(page_size),
        )
        if names
        else []
    )
    count = (
        A.query(
            "Rehab Order Item",
            fields=[{"COUNT": "name", "as": "total"}],
            filters=filters,
            limit=1,
            order_by=None,
        )
        if names
        else []
    )
    return A.no_store(
        {"data": result, "success": True, "total": int(count[0].total) if count else 0}
    )
