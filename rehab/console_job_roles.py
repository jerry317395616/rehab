"""Role management in the console for delegated rehabilitation administrators."""
import frappe
from rehab.console import console_role_management as management
from rehab.console import console_role_permissions as permissions
from rehab.console import console_roles as roles

from rehab.role_catalog import JOBS

PERMISSION_APPS = ("rehab", "healthcare")


def _restricted():
    return frappe.session.user not in ("Administrator", "Guest") and "康复系统管理员" in frappe.get_roles()


def _check(role):
    if not isinstance(role, str) or role not in JOBS:
        frappe.throw("当前账号仅可管理康复应用的岗位角色。", frappe.PermissionError)


def _list(current, page_size, keyword, disabled, desk_access, sort_field, sort_order):
    roles.require_reader()
    current = roles.integer(current, 1, 1_000_000)
    size = roles.integer(page_size, 1, 100)
    if not isinstance(sort_field, str) or sort_field not in roles.SORT_FIELDS or sort_order not in ("ascend", "descend"):
        frappe.throw(frappe._("Invalid sort"), frappe.ValidationError)
    filters = {"name": ["in", list(JOBS)]}
    for field, value in (("disabled", disabled), ("desk_access", desk_access)):
        if value not in (None, "", 0, 1, "0", "1"):
            frappe.throw(frappe._("Invalid filters"), frappe.ValidationError)
        if value not in (None, ""):
            filters[field] = int(value)
    if not isinstance(keyword, str) or len(keyword) > 120:
        frappe.throw(frappe._("Invalid filters"), frappe.ValidationError)
    direction = "asc" if sort_order == "ascend" else "desc"
    rows = roles.RoleReadQuery().get_query(
        table="Role", fields=list(roles.LIST_FIELDS), filters=filters,
        order_by=f"{sort_field} {direction}, name asc", limit=len(JOBS),
        db_query_compat=True, ignore_permissions=False,
    ).run(as_dict=True)
    needle = keyword.strip().casefold()
    matches = [r for r in rows if any(needle in s.casefold() for s in (r.name, r.role_name or "", JOBS[r.name]))]
    start = (current - 1) * size
    result = roles.response(matches[start:start + size], len(matches))
    for row in result["data"]:
        row["label"] = JOBS[row["name"]]
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def read_roles(current=1, page_size=20, keyword="", disabled=None, desk_access=None, sort_field="role_name", sort_order="ascend"):
    listing = _list if _restricted() else roles.get_roles
    return listing(current, page_size, keyword, disabled, desk_access, sort_field, sort_order)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_roles(current=1, page_size=20, keyword="", disabled=None, desk_access=None, sort_field="role_name", sort_order="ascend"):
    args = (current, page_size, keyword, disabled, desk_access, sort_field, sort_order)
    if not _restricted():
        return management.get_roles(*args)
    result = _list(*args)
    rights = management.access()
    for row in result["data"]:
        row.update(management.actions(management.role_doc(row["name"]), rights))
        row["can_rename"] = False
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_role(role):
    if not _restricted():
        return roles.get_role(role)
    _check(role)
    return {**roles.get_role(role), "label": JOBS[role]}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    options = management.get_options()
    options["job_workspace"] = _restricted() or frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()
    options["jobs_only"] = _restricted()
    if _restricted() and options["can_create"]:
        options["can_create"] = frappe.db.count("Role", {"name": ["in", list(JOBS)]}) < len(JOBS)
    return options


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_context(role):
    if not _restricted():
        return management.get_context(role)
    _check(role)
    context = management.get_context(role)
    context["role"]["label"] = JOBS[role]
    context["can_rename"] = False
    return context


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_catalog(role):
    if _restricted():
        _check(role)
    catalog = permissions.get_catalog(role)
    if role in JOBS:
        from rehab.role_templates import template

        catalog.update(template=template(role), label=JOBS[role])
    if not _restricted():
        return catalog
    return {**catalog, "label": JOBS[role],
            "objects": [row for row in catalog["objects"] if row["app"] in PERMISSION_APPS]}


def _check_permission_objects(names):
    if not names or not all(isinstance(name, str) and name for name in names):
        frappe.throw("请选择需要配置的业务对象。", frappe.ValidationError)
    modules = frappe.get_all("Module Def", filters={"app_name": ["in", PERMISSION_APPS]}, pluck="name")
    allowed = frappe.get_all(
        "DocType", filters={"name": ["in", names], "module": ["in", modules]}, pluck="name"
    ) if modules else []
    if set(names) - set(allowed):
        frappe.throw("当前账号仅可配置康复和医疗管理应用的业务权限。", frappe.PermissionError)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def permission_context(role, doctype):
    if _restricted():
        _check(role)
        _check_permission_objects([doctype])
    return permissions.get_context(role, doctype)


def _checked_data(data):
    if _restricted():
        data = frappe.parse_json(data) if isinstance(data, str) else data
        _check(data.get("role") if isinstance(data, dict) else None)
    return data


@frappe.whitelist(allow_guest=True, methods=["POST"])
def create_role(data):
    if _restricted():
        data = management.payload(data, ("values",))
        values = data.get("values")
        _check(values.get("role_name") if isinstance(values, dict) else None)
    return management.create_role(data)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def rename_role(data):
    if _restricted():
        frappe.throw("康复岗位使用固定的角色标识。", frappe.PermissionError)
    return management.rename_role(data)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def delete_role(data):
    return management.delete_role(_checked_data(data))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def preview_change(data):
    return management.preview_change(_checked_data(data))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_role(data):
    return management.save_role(_checked_data(data))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def preview_permissions(data):
    return permissions.preview_change(_permission_data(data))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_permissions(data):
    return permissions.save_permissions(_permission_data(data))


def _permission_data(data):
    if _restricted():
        data = management.payload(data, {"role", "changes", "token"})
        _check(data.get("role"))
        changes = data.get("changes")
        if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
            frappe.throw("请一次提交 1 到 100 个业务对象的变更。", frappe.ValidationError)
        _check_permission_objects([row.get("doctype") if isinstance(row, dict) else None for row in changes])
    return data
