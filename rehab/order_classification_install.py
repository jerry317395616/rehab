"""Add only the approved new dictionary rights; preserve subsequent revocations."""

import frappe

from rehab import system_admin_bootstrap as B
from rehab.order_classification import TYPE, CATEGORY

MARKER = "rehab.order_classification.v1.permissions"


def install():
    if B.done(MARKER):
        return
    data = B.baseline()
    role = data["role"]["role_name"]
    if not frappe.db.exists("Role", role):
        B.mark(MARKER)
        return
    # Never replace existing site-owned rights, including deliberately empty
    # matrices. The marker prevents a later migrate restoring revoked rights.
    permissions = {
        dt: data["permissions"][dt]
        for dt in (TYPE, CATEGORY)
        if not frappe.db.exists("Custom DocPerm", {"parent": dt, "role": role})
    }
    if permissions:
        subset = {**data, "permissions": permissions}
        B.validate_permissions(subset)
        B.seed_permissions(subset)
    B.mark(MARKER)
