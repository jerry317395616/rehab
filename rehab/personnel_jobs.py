"""Job assignment within the rehabilitation personnel directory."""

import frappe
from frappe.permissions import AUTOMATIC_ROLES
from rehab.console import console_user_creation as creation
from rehab.console import console_user_roles as native_roles

from rehab import charge_access as access
from rehab.personnel_directory import require_staff_account
from rehab.role_catalog import JOBS
from rehab.screening_api import atomic


def _options():
    active = {row.name: bool(row.desk_access) for row in creation.assignable_roles()}
    can_appoint = frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()
    return [
        dict(name=key, label=label, desk_access=active[key])
        for key, label in JOBS.items()
        if key in active and (key != "康复系统管理员" or can_appoint)
    ]


def _selected(data, options):
    selected = native_roles.names_value(data, "roles")
    if set(selected) - {row["name"] for row in options}:
        creation.field_error("roles", "包含未启用或无权分配的康复岗位，请重新选择。")
    return selected


@frappe.whitelist(methods=["GET"])
def creation_options():
    can_create, can_assign, *_ = creation.creation_access()
    options = _options() if can_assign else []
    return access.no_store(dict(can_create=can_create, can_assign_roles=bool(options), roles=options,
                                email_invitation_available=can_create and creation.invitation_available()))


def validate_new_account(data):
    if "roles" not in data or data["roles"] == []:
        return
    _, can_assign, *_ = creation.creation_access()
    if not can_assign:
        access.fail("当前账号无权分配人员岗位。", frappe.PermissionError)
    _selected(data, _options())


def _target(user, *, lock=False):
    rights = native_roles.access()
    if not rights["can_view"]:
        access.fail("当前账号无权查看人员岗位。", frappe.PermissionError)
    name = access.text(user)
    require_staff_account(name)
    doc = frappe.get_doc("User", name, for_update=lock)
    doc.check_permission("read")
    if {row.role for row in doc.roles} - set(AUTOMATIC_ROLES) == {"Patient"}:
        access.fail("患者账号不能办理人员岗位授权。", frappe.PermissionError)
    return doc, rights


@frappe.whitelist(methods=["GET"])
def get_jobs(user):
    doc, rights = _target(user)
    profile_managed = bool(native_roles.profiles_of(doc))
    can_edit = not profile_managed and native_roles.editable(doc, rights)
    options = _options() if can_edit else []
    editable_keys = {row["name"] for row in options}
    current = {row.role for row in doc.roles}
    preserved = list(current - editable_keys)
    return access.no_store(dict(
        user=doc.name, modified=str(doc.modified), can_edit=can_edit, profile_managed=profile_managed,
        options=options, selected=[key for key in JOBS if key in current and key in editable_keys],
        fixed_jobs=[label for key, label in JOBS.items() if key in current and key not in editable_keys],
        requires_desk=doc.user_type == "System User" and not (
            preserved and frappe.db.exists("Role", {"name": ["in", preserved], "desk_access": 1})
        ),
    ))


@frappe.whitelist(methods=["POST"])
@atomic
def save_jobs(data):
    data = access.payload(data, {"user", "modified", "roles", "confirm_loss_of_desk_access"})
    doc, rights = _target(data.get("user"), lock=True)
    if native_roles.profiles_of(doc) or not native_roles.editable(doc, rights):
        access.fail("当前账号或角色配置不允许在人员管理中修改此人的康复岗位。", frappe.PermissionError)
    doc.check_permission("write")
    access.version(doc, data.get("modified"))
    if "roles" not in data:
        creation.field_error("roles", "请选择需要保存的康复岗位。")
    options = _options()
    selected = set(_selected(data, options))
    editable = {row["name"] for row in options}
    current = {row.role for row in doc.roles}
    if selected == current & editable:
        return access.no_store(dict(name=doc.name))
    expected = (current - editable) | selected
    for row in list(doc.roles):
        if row.role not in expected:
            doc.remove(row)
    for key in JOBS:
        if key in selected - current:
            doc.append("roles", {"role": key})
    if doc.user_type == "System User" and not doc.has_desk_access() and data.get("confirm_loss_of_desk_access") is not True:
        access.fail("移除最后一个工作台岗位后，此人将无法进入工作台，请确认后保存。")
    doc.save()
    if {row.role for row in doc.roles} != expected:
        access.fail("账号规则与所选岗位冲突，请重新核对。")
    from rehab.personnel_center import record
    def labels(names):
        return "、".join(JOBS[j] for j in JOBS if j in names) or "无"
    record({"user": doc.name}, "岗位调整", "康复岗位管理", labels(current) + " → " + labels(expected))
    frappe.clear_cache(user=doc.name)
    return access.no_store(dict(name=doc.name))
