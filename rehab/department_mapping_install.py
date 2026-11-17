"""Additive schema constraints and one-time, narrowly scoped default rights."""

import frappe

from rehab import system_admin_bootstrap as B
from rehab.department_mapping import TYPE

MARKER = "rehab.department_mapping.v1.permissions"


def install():
    frappe.db.add_unique(
        TYPE, ["company", "department", "medical_department"], "unique_department_medical_mapping"
    )
    install_permissions()


def install_permissions():
    if B.done(MARKER):
        return
    data = B.baseline()
    role = data["role"]["role_name"]
    if frappe.db.exists("Role", role) and not frappe.db.exists(
        "Custom DocPerm", {"parent": TYPE, "role": role}
    ):
        subset = {**data, "permissions": {TYPE: data["permissions"][TYPE]}}
        B.validate_permissions(subset)
        B.seed_permissions(subset)
    B.mark(MARKER)
