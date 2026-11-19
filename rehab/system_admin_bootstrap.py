"""One-time, site-owned defaults for the explicitly configured management role.

The JSON is an approved permission snapshot, not an authorization shortcut.
Frappe DocPerm/Custom DocPerm and the existing business guards remain authoritative.
"""
import json
from pathlib import Path

import frappe

PREFIX = "rehab.system_admin_bootstrap.v1"
ROLE = "康复系统管理员"
CREATED = PREFIX + ".created"
ADOPTED = PREFIX + ".adopted"
DELEGATION = PREFIX + ".permission_administration"
GRANT = "I-ONE Permission Administration"
RULE_FIELDS = (
    "permlevel", "if_owner", "read", "write", "create", "delete", "submit",
    "cancel", "amend", "report", "export", "import", "share", "print", "email",
    "select", "mask",
)


def baseline():
    path = Path(__file__).with_name("setup_defaults") / "system_administrator.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1 or set(data) != {
        "schema", "role", "permissions", "permission_administration"
    }:
        frappe.throw("康复管理员默认授权文件版本无效。")
    if not data["role"].get("role_name") or not data["permissions"]:
        frappe.throw("康复管理员默认授权文件缺少角色或权限。")
    return data


def done(marker):
    return bool(frappe.db.exists("Patch Log", {"patch": marker, "skipped": 0}))


def mark(marker):
    from frappe.modules.patch_handler import update_patch_log
    update_patch_log(marker)


def validate_permissions(data):
    """Preflight the entire snapshot before creating a role or any override."""
    from frappe.core.doctype.doctype.doctype import validate_permissions as native_validate
    role = data["role"]["role_name"]
    meta = frappe.get_meta("Custom DocPerm")
    for doctype, rules in data["permissions"].items():
        if not frappe.db.exists("DocType", doctype):
            frappe.throw(f"管理员默认授权依赖 {doctype}，请先安装匹配版本的依赖应用。")
        if not rules or any(set(row) != set(RULE_FIELDS) for row in rules):
            frappe.throw(f"{doctype} 的管理员默认权限字段不完整。")
        keys = [(row["permlevel"], row["if_owner"]) for row in rules]
        if len(keys) != len(set(keys)):
            frappe.throw(f"{doctype} 的管理员默认权限级别重复。")
        for row in rules:
            if any(type(value) is not int or value < 0 for value in row.values()):
                frappe.throw(f"{doctype} 的管理员默认权限数值无效。")
            if any(value not in (0, 1) for key, value in row.items() if key != "permlevel"):
                frappe.throw(f"{doctype} 的管理员默认权限须为 0 或 1。")
            if any(not meta.has_field(key) for key in row):
                frappe.throw("当前 Frappe 版本不支持管理员默认权限字段。")
        doc = frappe.get_doc("DocType", doctype)
        doc.set("permissions", [{"role": role, **row} for row in rules])
        native_validate(doc)
        actual = [{key: int(row.get(key) or 0) for key in RULE_FIELDS} for row in doc.permissions]
        if actual != rules:
            frappe.throw(f"{doctype} 的管理员默认权限与当前原生规则不兼容。")


def seed_permissions(data):
    from frappe.permissions import setup_custom_perms
    role = data["role"]["role_name"]
    for doctype, rules in data["permissions"].items():
        # Native copier preserves the complete default matrix for OTHER roles.
        setup_custom_perms(doctype)
        if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role}):
            frappe.throw("管理员角色已有现场权限，不能以安装默认值覆盖。")
        for row in rules:
            # Every right is explicit, including export=0; native defaults must
            # not introduce rights absent from the approved snapshot.
            frappe.get_doc(dict(
                doctype="Custom DocPerm", parent=doctype, parenttype="DocType",
                parentfield="permissions", role=role, **row,
            )).insert(ignore_permissions=True)
    from frappe.core.doctype.doctype.doctype import clear_permissions_cache
    for doctype in data["permissions"]:
        clear_permissions_cache(doctype)


def seed_delegation(data):
    """Optional Ione integration: fixed approved modules, never all future apps."""
    if done(DELEGATION) or not frappe.db.exists("DocType", GRANT):
        return
    role = data["role"]["role_name"]
    grant = data.get("permission_administration")
    if grant and not frappe.db.exists(GRANT, {"manager_role": role}):
        installed = set(frappe.get_installed_apps()) - {"frappe"}
        available = {row.name for row in frappe.get_all(
            "Module Def", filters={"app_name": ["in", sorted(installed)]},
            fields=["name"],
        )}
        modules = sorted(set(grant["modules"]) & available)
        if not modules:
            frappe.throw("管理员默认权限配置范围没有已安装的业务模块。")
        # This is the existing native controller, including its supervisor and
        # installed-module validation. No user, role assignment or range is copied.
        frappe.get_doc(dict(
            doctype=GRANT, manager_role=role, enabled=grant["enabled"],
            can_edit=grant["can_edit"], modules=[dict(module=m) for m in modules],
        )).insert(ignore_permissions=True)
    mark(DELEGATION)


def install():
    """Fresh install gets defaults; existing roles and later revocations win."""
    data = baseline()
    role = data["role"]["role_name"]
    if done(ADOPTED):
        return
    created = done(CREATED)
    if created and not frappe.db.exists("Role", role):
        return  # The site's administrator deliberately removed the role.
    point = "rehab_system_admin_defaults"
    frappe.db.savepoint(point)
    try:
        if not created:
            if frappe.db.exists("Role", role):
                # Even a deliberately empty/disabled pre-existing role is site
                # configuration. Never infer that its missing rights need repair.
                mark(ADOPTED)
                return
            validate_permissions(data)
            frappe.get_doc(dict(doctype="Role", **data["role"])).insert(ignore_permissions=True)
            seed_permissions(data)
            mark(CREATED)
        seed_delegation(data)
    except Exception:
        frappe.db.rollback(save_point=point)
        raise
