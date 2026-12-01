"""Initialize narrowly scoped treatment collection rights once per site."""
import frappe

from rehab.execution_charge_scope import ROLE
from rehab.system_admin_bootstrap import done, mark

MARKER = "rehab.execution_charging.cashier.v1"


def install():
    if done(MARKER):
        return
    from frappe.permissions import get_rights, setup_custom_perms

    rights = {
        "Sales Invoice": ("read", "create", "write", "submit"),
        "Payment Entry": ("read", "create", "write", "submit"),
        "Item Price": ("read",), "Price List": ("select",),
        "Account": ("read",), "Mode of Payment": ("read",), "Customer": ("select", "read"),
    }
    for doctype, needed in rights.items():
        if not frappe.db.exists("DocType", doctype):
            frappe.throw(f"收费岗位需要已安装 {doctype}。")
        if any(row.role == ROLE for row in frappe.get_meta(doctype).permissions):
            continue
        setup_custom_perms(doctype)
        flags = {right: int(right in needed) for right in get_rights(doctype)}
        frappe.get_doc(dict(doctype="Custom DocPerm", parent=doctype, parenttype="DocType",
                       parentfield="permissions", permlevel=0, if_owner=0, role=ROLE,
                       **{**flags, "mask": 0})).insert(ignore_permissions=True)
        mark(MARKER + "." + doctype)
        frappe.clear_cache(doctype=doctype)
    mark(MARKER)
