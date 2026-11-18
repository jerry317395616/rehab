"""Add the Rehab staff fields, minimum default rights and sidebar entry."""

import frappe

from rehab import system_admin_bootstrap as B
from rehab.medical_staff import COMPANY, KIND, KINDS, POST, REGISTRATION, TYPE

MARKER = "rehab.medical_staff.v1.permissions"
MENU = "rehab.medical_staff.v1.menu"
REGISTRATION_MARKER = "rehab.medical_staff.v1.scoped_registration"


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    fields = [
        dict(fieldname=KIND, label="医务人员类别", fieldtype="Select", options="\n" + "\n".join(KINDS), insert_after="practitioner_type"),
        dict(fieldname=COMPANY, label="服务机构", fieldtype="Link", options="Company", insert_after=KIND),
        dict(fieldname=POST, label="院内岗位", fieldtype="Data", insert_after="designation"),
    ]
    meta = frappe.get_meta(TYPE)
    for field in fields:
        existing = meta.get_field(field["fieldname"])
        if existing and (existing.fieldtype != field["fieldtype"] or (existing.options or "") != field.get("options", "")):
            frappe.throw("医务人员扩展字段与现有配置冲突。")
    missing = [field for field in fields if not meta.has_field(field["fieldname"])]
    if missing:
        create_custom_fields({TYPE: missing}, update=False)
    install_permissions()
    install_registration_permission()
    install_menu()


def install_registration_permission():
    if B.done(REGISTRATION_MARKER) or not frappe.db.exists("DocType", REGISTRATION):
        return
    data = B.baseline()
    role = data["role"]["role_name"]
    if frappe.db.exists("Role", role) and not frappe.db.exists(
        "Custom DocPerm", {"parent": REGISTRATION, "role": role}
    ):
        enabled = {"read", "create", "write"}
        rules = [{key: int(key in enabled) for key in B.RULE_FIELDS}]
        subset = {**data, "permissions": {REGISTRATION: rules}}
        B.validate_permissions(subset)
        B.seed_permissions(subset)
    B.mark(REGISTRATION_MARKER)


def install_permissions():
    if B.done(MARKER):
        return
    from frappe.core.doctype.doctype.doctype import clear_permissions_cache

    data = B.baseline()
    role = data["role"]["role_name"]
    if frappe.db.exists("Role", role):
        for dt in (TYPE, "Employee"):
            default = {**data, "permissions": {dt: data["permissions"][dt]}}
            B.validate_permissions(default)
            filters = dict(parent=dt, role=role, permlevel=0, if_owner=0)
            row = frappe.db.get_value("Custom DocPerm", filters, "name")
            if row:
                rights = dict(create=1, write=1, read=1, select=1) if dt == TYPE else dict(select=1)
                frappe.db.set_value("Custom DocPerm", row, rights)
            elif not frappe.db.exists("Custom DocPerm", dict(parent=dt, role=role)):
                B.seed_permissions(default)
            clear_permissions_cache(dt)
    B.mark(MARKER)


def install_menu():
    if B.done(MENU) or "ione_core" not in frappe.get_installed_apps():
        return
    from frappe.desk.doctype.custom_sidebar.custom_sidebar import get_customization, save_site_sidebar

    custom = get_customization("Rehab", None)
    if custom:
        doc = frappe.get_doc("Custom Sidebar", custom.name)
        rows = [row.as_dict() for row in doc.sidebar_items]
        if not any(row.get("link_type") == "DocType" and row.get("link_to") == TYPE for row in rows):
            index = next((i + 1 for i, row in enumerate(rows) if row.get("link_to") == "Medical Department"), len(rows))
            rows.insert(index, dict(type="Link", label="医务人员管理", link_type="DocType", link_to=TYPE,
                                    child=1, added=1, hidden=0))
            save_site_sidebar("Rehab", items=rows, label=doc.get("label"))
    B.mark(MENU)
