"""Read-only charge components, with native scopes at every master boundary."""

from decimal import Decimal

import frappe

from rehab import charge_access as A
from rehab import order_item_charges as C
from rehab.charge_price_api import current_prices


def can_read():
    return all(A.can(dt, "read") for dt in ("Rehab Order Item", "Item", "Item Price"))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_prices(therapy_type, price_list, on_date=None):
    from rehab.therapy_catalog import get_treatment

    context = get_treatment(therapy_type)
    if (
        "rehab_order_items" not in context["read_fields"]
        or "order_item" not in context["child_read_fields"]["rehab_order_items"]
    ):
        A.fail("缺少关联医嘱查看权限。", frappe.PermissionError)
    A.require("Rehab Order Item", "read")
    A.require("Item", "read")
    if (
        "charge_items" not in A.fields("Rehab Order Item", ["charge_items"])
        or not set(C.FIELDS).issubset(A.fields(C.CHILD, C.FIELDS, parent="Rehab Order Item"))
        or "stock_uom" not in A.fields("Item", ["stock_uom"])
    ):
        A.fail("缺少收费关联或计价单位查看权限。", frappe.PermissionError)
    lines = []
    restricted = context["hidden_links"]
    order_labels = "item_name" in A.fields("Rehab Order Item", ["item_name"])
    for relation in context["item"].get("rehab_order_items", []):
        order = A.checked("Rehab Order Item", relation["order_item"])
        # Legacy charge-scheme definitions cannot be silently interpreted as a
        # direct Item list. Do not turn unknown prices into a zero reference.
        if not order.use_direct_charges:
            lines.append(
                dict(
                    key=order.name,
                    order_item=order.name,
                    order_label=order.item_name if order_labels else order.name,
                    price={"status": "legacy"},
                )
            )
            continue
        for row in order.charge_items:
            if row.enabled:
                lines.append(
                    dict(
                        key=order.name + ":" + row.name,
                        order_item=order.name,
                        order_label=order.item_name if order_labels else order.name,
                        item_code=row.item_code,
                        default_qty=row.default_qty,
                        uom=row.uom,
                        requirement=row.requirement,
                        quantity_mode=row.quantity_mode,
                    )
                )
    names = sorted({row["item_code"] for row in lines if "item_code" in row})
    readable = A.fields("Item", ["item_name", "stock_uom"])
    items = (
        A.query("Item", fields=["name", *readable], filters={"name": ["in", names]}, limit=None)
        if names
        else []
    )
    prices = current_prices(items, A.text(price_list), on_date)
    visible = {row.name: row for row in items}
    result = []
    for row in lines:
        code = row.get("item_code")
        if code and code not in visible:
            restricted = True
            continue
        if code:
            row["item_label"] = visible[code].get("item_name") or code
            price = row["price"] = prices[code]
            # A reference for this component's default quantity, not a final
            # therapy total: optional lines and actual quantities remain explicit.
            if price["status"] == "priced" and price["uom"] == row["uom"]:
                row["reference_amount"] = str(
                    Decimal(str(price["amount"])) * Decimal(str(row["default_qty"]))
                )
            elif price["status"] == "priced":
                row["price"] = {"status": "unit_mismatch"}
        result.append(row)
    return A.no_store(dict(data=result, restricted=restricted, success=True))
