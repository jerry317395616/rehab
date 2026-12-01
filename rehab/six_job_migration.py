"""Migrate only the named roles shipped by Rehab. This is one transaction; do not commit here."""
import frappe

from rehab.role_catalog import FUNCTIONS, JOBS
from rehab.rehab.doctype.rehab_individual_authorization.rehab_individual_authorization import GRANT

RETIRED = set(FUNCTIONS) | {"Rehab Manager", "Rehab System Administrator"}
MARKER = "rehab.six_jobs.v1"

def migrate():
    from rehab.system_admin_bootstrap import done, mark
    if done(MARKER):
        return
    if not frappe.db.table_exists(GRANT):
        frappe.throw("请先同步康复个人专项授权的数据结构。")
    present = set(frappe.get_all("Role", filters={"name": ["in", sorted(RETIRED)]}, pluck="name"))
    missing = [role for role in JOBS if not frappe.db.exists("Role", role)]
    if missing:
        frappe.throw("康复岗位尚未就绪：" + "、".join(missing))
    if not present:
        mark(MARKER)
        return
    rows = frappe.get_all("Has Role", filters={"role": ["in", sorted(present)]}, fields=["name","parent","parenttype","role"])
    users = [row for row in rows if row.parenttype == "User"]
    for row in rows:
        if row.parenttype in {"Page", "Workspace", "Report"}:
            if frappe.db.get_value(row.parenttype, row.parent, "module") != "Rehab":
                frappe.throw("有其他应用的页面仍使用待迁移角色，请核对：" + row.parent)
        elif row.parenttype != "User":
            frappe.throw("尚有角色配置引用旧角色，请先核对：" + row.parenttype)
    for row in users:
        if row.role not in FUNCTIONS:
            frappe.throw("现有综合管理授权需要人工对照机构和科室范围，迁移已停止。")
        if not frappe.db.exists(GRANT, {"account":row.parent, "function_key":row.role}):
            enabled = bool(frappe.db.get_value("User",row.parent,"enabled") and not frappe.db.get_value("Role",row.role,"disabled"))
            frappe.get_doc(dict(doctype=GRANT, account=row.parent, function_key=row.role,
                enabled=int(enabled), reason="由既有康复角色迁移，保留该账号原有专项资格。")).insert(ignore_permissions=True)
    # A custom matrix is authoritative even if its final surviving role is removed.
    # Restoring standard defaults implicitly could grant access to unrelated users.
    parents = set(frappe.get_all("Custom DocPerm", filters={"role":["in",sorted(present)]}, pluck="parent"))
    for parent in parents:
        remaining = frappe.db.exists("Custom DocPerm", {"parent":parent,"role":["not in",sorted(present)]})
        standard = frappe.db.exists("DocPerm", {"parent":parent,"role":["not in",sorted(present)]})
        if not remaining and standard:
            frappe.throw("删除最后一条自定义规则会改变其他岗位的权限，请核对：" + parent)
    for row in rows:
        frappe.db.delete("Has Role", {"name": row.name})
    for table in ("DocPerm","Custom DocPerm"):
        frappe.db.delete(table, {"role":["in",sorted(present)]})
    # Native deletion also checks for site-specific links. Never force-delete these.
    for role in sorted(present):
        frappe.delete_doc("Role", role, ignore_permissions=True)
    for account in {row.parent for row in users}:
        frappe.clear_cache(user=account)
    frappe.clear_cache()
    mark(MARKER)
