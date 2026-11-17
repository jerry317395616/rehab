"""Rehab-owned field, one-time native rights and additive menu entry."""

import frappe

from rehab import system_admin_bootstrap as B
from rehab.medical_departments import TYPE, STATE

MARKER = "rehab.medical_department.v1.permissions"
MENU_MARKER = "rehab.medical_department.v1.menu"


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    field = frappe.get_meta(TYPE).get_field(STATE)
    if field and (field.fieldtype != "Check" or field.permlevel != 1 or field.read_only):
        frappe.throw("医疗科室全局状态字段与 Rehab 定义冲突。")
    if not field:
        create_custom_fields({TYPE: [dict(fieldname=STATE, label="全局停用", fieldtype="Check",
            permlevel=1, default="0", insert_after="patient_care_type", no_copy=1,
            description="影响所有机构的新科室选择；历史记录保留。") ]}, update=False)
    install_permissions()
    install_menu()


def install_permissions():
    if B.done(MARKER):
        return
    from frappe.permissions import setup_custom_perms
    from frappe.core.doctype.doctype.doctype import clear_permissions_cache

    data = B.baseline()
    role = data["role"]["role_name"]
    if frappe.db.exists("Role", role):
        B.validate_permissions({**data, "permissions": {TYPE: data["permissions"][TYPE]}})
        setup_custom_perms(TYPE)
        # Explicitly approved upgrade of this role and this master only. Other
        # flags, owner constraints and roles remain site-owned. Never regrant later.
        rows = frappe.get_all("Custom DocPerm", filters={"parent": TYPE, "role": role},
                              fields=["name", "permlevel", "if_owner"])
        for rule in data["permissions"][TYPE]:
            row = next((r for r in rows if r.permlevel == rule["permlevel"] and not r.if_owner), None)
            if row:
                rights = {k: rule[k] for k in ("read", "write", "create", "delete", "select")}
                frappe.db.set_value("Custom DocPerm", row.name, rights)
            else:
                frappe.get_doc(dict(doctype="Custom DocPerm", parent=TYPE, parenttype="DocType",
                    parentfield="permissions", role=role, **rule)).insert(ignore_permissions=True)
        clear_permissions_cache(TYPE)
        care = "Patient Care Type"
        if not frappe.db.exists("Custom DocPerm", {"parent": care, "role": role}):
            subset = {**data, "permissions": {care: data["permissions"][care]}}
            B.validate_permissions(subset)
            B.seed_permissions(subset)
    B.mark(MARKER)


def install_menu():
    if B.done(MENU_MARKER) or "ione_core" not in frappe.get_installed_apps():
        return
    from frappe.desk.doctype.custom_sidebar.custom_sidebar import get_customization, save_site_sidebar

    custom = get_customization("Rehab", None)
    if custom:
        doc = frappe.get_doc("Custom Sidebar", custom.name)
        rows = [r.as_dict() for r in doc.sidebar_items]
        if not any(r.get("link_type") == "DocType" and r.get("link_to") == TYPE for r in rows):
            index = next((i + 1 for i, r in enumerate(rows) if r.get("link_to") == "Rehab Therapy Team"), len(rows))
            rows.insert(index, dict(type="Link", label="医疗科室管理", link_type="DocType",
                                    link_to=TYPE, child=1, added=1, hidden=0))
            save_site_sidebar("Rehab", items=rows, label=doc.get("label"))
    B.mark(MENU_MARKER)
