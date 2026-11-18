"""Rehab's employee directory navigation and read-only clinical impact."""

import frappe
from frappe.utils import now_datetime

from rehab import charge_access as A, system_admin_bootstrap as B

ACCESS = "I-ONE Employee Directory"
MARKER = "rehab.employee_directory.v1.permissions"
MENU = "rehab.employee_directory.v1.menu"


def install():
    if "ione_core" not in frappe.get_installed_apps() or not frappe.db.exists("DocType", ACCESS):
        return
    if not B.done(MARKER):
        data = B.baseline()
        role = data["role"]["role_name"]
        if frappe.db.exists("Role", role):
            rules = {}
            for dt, enabled in ((ACCESS, {"read", "create", "write"}), ("Designation", {"select"})):
                if not frappe.db.exists("Custom DocPerm", {"parent":dt, "role":role}):
                    rules[dt] = [{key: int(key in enabled) for key in B.RULE_FIELDS}]
            if rules:
                settings = {**data, "permissions":rules}
                B.validate_permissions(settings)
                B.seed_permissions(settings)
        B.mark(MARKER)
    if B.done(MENU):
        return
    from frappe.desk.doctype.custom_sidebar.custom_sidebar import get_customization, save_site_sidebar

    custom = get_customization("Rehab", None)
    if custom:
        doc = frappe.get_doc("Custom Sidebar", custom.name)
        rows = [row.as_dict() for row in doc.sidebar_items]
        if not any(row.get("link_type") == "DocType" and row.get("link_to") == ACCESS for row in rows):
            position = next((i + 1 for i, row in enumerate(rows) if row.get("link_to") == "Department"), len(rows))
            rows.insert(position, dict(type="Link", label="员工管理", link_type="DocType", link_to=ACCESS,
                                       child=1, added=1, hidden=0))
            save_site_sidebar("Rehab", items=rows, label=doc.get("label"))
    B.mark(MENU)


def impact(employee):
    dt = "Healthcare Practitioner"
    visible = A.fields(dt, ("employee", "practitioner_name", "user_id", "status"))
    people = []
    if "employee" in visible and A.can(dt, "read"):
        rows = A.query(dt, fields=["name", *visible], filters={"employee":employee.name}, limit=50)
        people = [r for r in rows if A.can(dt, "read", frappe.get_lazy_doc(dt, r.name))]
    accounts = {employee.user_id, *(row.get("user_id") for row in people)} - {None, ""}
    impacts = {}
    for dt, field, filters, label in (
        ("Rehab Staff Roster Slot", "therapist", {"enabled":1,"ends_at":[">=",now_datetime()]}, "待处理班次"),
        ("Rehab Treatment Task", "assigned_to", {"status":["in", ["Scheduled", "Accepted"]]}, "未完成治疗任务"),
    ):
        required = {field, "company", *filters}
        if accounts and A.can(dt, "read") and required.issubset(A.fields(dt, required)):
            rows = A.query(dt, fields=[{"COUNT":"name","as":"total"}],
                filters={**filters, field:["in", sorted(accounts)], "company":employee.company}, order_by=None, limit=1)
            impacts[label] = int(rows[0].total) if rows else 0
    return dict(practitioners=[{key: r.get(key) for key in ("name","practitioner_name","status") if key in r}
                               for r in people], counts=impacts)
