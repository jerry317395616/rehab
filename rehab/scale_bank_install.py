"""One-time additive native grants for the versioned scale library."""

import frappe
from frappe.core.doctype.doctype.doctype import clear_permissions_cache
from frappe.permissions import setup_custom_perms

from rehab import system_admin_bootstrap as B
from rehab.scale_bank import PARAMETER, TEMPLATE

MARKER = "rehab.scale_bank.v1.system_admin_permissions"


def install_permissions():
    if B.done(MARKER) or not frappe.db.exists("Role", B.ROLE):
        return
    data = B.baseline()
    rules = {doctype: data["permissions"][doctype] for doctype in (TEMPLATE, PARAMETER)}
    B.validate_permissions({**data, "permissions": rules})
    for doctype, (rule,) in rules.items():
        setup_custom_perms(doctype)
        rows = frappe.get_all(
            "Custom DocPerm",
            filters=dict(parent=doctype, role=B.ROLE, permlevel=rule["permlevel"], if_owner=rule["if_owner"]),
            fields=["name", *B.RULE_FIELDS],
        )
        if not rows:
            frappe.get_doc(dict(
                doctype="Custom DocPerm", parent=doctype, parenttype="DocType",
                parentfield="permissions", role=B.ROLE, **rule,
            )).insert(ignore_permissions=True)
        else:
            for row in rows:
                missing = {field: value for field, value in rule.items()
                           if field not in ("permlevel", "if_owner") and value and not row.get(field)}
                if missing:
                    frappe.db.set_value("Custom DocPerm", row.name, missing)
        clear_permissions_cache(doctype)
    B.mark(MARKER)
