"""Create or complete a person's native records in the current request transaction."""
import hashlib
import json
import unicodedata
from uuid import UUID

import frappe
from frappe.desk.form.linked_with import capture_pending_side_effects, discard_side_effects_since
from rehab.console import console_employees as employees
from rehab.console import console_user_creation as users
from rehab.console.navigation import require_staff

from rehab import charge_access as A
from rehab import medical_staff as staff
from rehab.personnel_jobs import validate_new_account
from rehab.rehab.doctype.rehab_personnel_onboarding_receipt.rehab_personnel_onboarding_receipt import recording
from rehab.screening_api import atomic

RECEIPT = "Rehab Personnel Onboarding Receipt"
TYPES = ("user", "employee", "practitioner")


def _read_selected(ids):
    user = A.checked("User", ids["user"], lock=True) if ids.get("user") else None
    employee = None
    if ids.get("employee"):
        employees.access()
        employee = employees._checked(ids["employee"], lock=True)
    practitioner = staff._directory_doc(ids["practitioner"], lock=True) if ids.get("practitioner") else None
    return user, employee, practitioner


def _name(record):
    parts = [record.get(k) or "" for k in ("first_name", "middle_name", "last_name")]
    if not all(isinstance(part, str) for part in parts):
        A.fail("请输入有效的人员姓名。")
    # Older records may have different case, component boundaries, or spacing.
    return "".join(unicodedata.normalize("NFKC", "".join(parts)).casefold().split())


def _check_identity(user, employee, practitioner):
    records = [r for r in (user, employee, practitioner) if r is not None]
    if len(records) < 2:
        return
    names = {_name(r) for r in records}
    if len(names) != 1 or "" in names:
        A.fail("账号、员工与医务档案的姓名不一致，请核对人员身份后办理。")
    if employee and practitioner and employee.get("company") != practitioner.get(staff.COMPANY):
        A.fail("员工与医务档案须属于同一机构。")


def _check_links(ids, employee, practitioner):
    # A conflict can be outside the caller's scope. Never return the other ID.
    for record, field, target in ((employee, "user_id", "user"),
                                  (practitioner, "user_id", "user"),
                                  (practitioner, "employee", "employee")):
        if record and record.get(field) and record.get(field) != ids[target]:
            A.fail("该档案已有关联，请在人员列表核对并选中同一人的完整档案。")
    for target, dt, field, source in (
        ("employee", employees.TYPE, "user_id", "user"),
        ("practitioner", staff.TYPE, "user_id", "user"),
        ("practitioner", staff.TYPE, "employee", "employee"),
    ):
        if ids[source] and frappe.db.get_value(
            dt, {field: ids[source], "name": ["!=", ids[target] or ""]}, "name", for_update=True
        ):
            A.fail("所选资料已与其他人员档案关联，请核对原档案。")


def _link_employee(employee, user, existing):
    if not user or employee.user_id == user:
        return
    employees.access("write" if existing else "create")
    if "user_id" not in employees.fields(["user_id"], write=True):
        A.fail("当前账号没有维护员工登录账号字段的权限。", frappe.PermissionError)
    employee.user_id = user
    try:
        # Preserve ERPNext's role, duplicate-user and identity checks while
        # retaining the directory adapter's protection against implicit grants.
        employees._save(employee, "profile")
    except frappe.PermissionError:
        A.fail("无权将该账号关联到员工。请由具备目标角色绑定权限的管理员办理。", frappe.PermissionError)
    A.audit(employee, "关联员工个人登录账号")


def _create_or_link(existing, account_values, employee_values, practitioner_values, link_employee_account):
    user, employee, practitioner = _read_selected(existing)
    _check_identity(user or account_values, employee or employee_values, practitioner or practitioner_values)
    ids = {key: existing.get(key) for key in TYPES}
    combined = sum(v is not None for v in (user or account_values, employee or employee_values,
                                            practitioner or practitioner_values)) > 1
    if combined:
        if employee and employee.status != "Active":
            A.fail("仅在职员工可以办理身份关联。")
        if practitioner and practitioner.status != "Active":
            A.fail("请核对医务档案启用状态后办理。")
        if user and (user.name in ("Administrator", "Guest") or not user.enabled or user.user_type != "System User"):
            A.fail("请选择已启用的个人工作台账号。")
        _check_links(ids, employee, practitioner)
    if account_values is not None:
        validate_new_account(account_values)
        result = users.create_user(account_values)
        if combined and not result["can_login_console"]:
            A.fail("关联员工或医务档案需要启用的工作台账号，请选择可授权的桌面角色，或先办理档案。")
        ids["user"] = result["name"]
    if employee_values is not None:
        ids["employee"] = employees.save({"values": employee_values})["name"]
        employee = frappe.get_doc(employees.TYPE, ids["employee"], for_update=True)
    # A clinician's account and employee are linked by their practitioner
    # record. Linking the login directly to Employee also enables HR identity
    # and therefore needs a separate, explicit choice for a clinician.
    clinical_profile = practitioner is not None or practitioner_values is not None
    if employee and (not clinical_profile or link_employee_account):
        _link_employee(employee, ids["user"], existing=bool(existing.get("employee")))
    links = {field: ids[key] for field, key in (("user_id", "user"), ("employee", "employee"))
             if ids[key] and (not practitioner or practitioner.get(field) != ids[key])}
    if practitioner_values is not None:
        ids["practitioner"] = staff.save({"values": {**practitioner_values, **links}})["name"]
    elif practitioner and links:
        staff.save({"name": practitioner.name, "modified": str(practitioner.modified), "values": links})
    return ids


def _request_identity(request_id, data):
    try:
        request = UUID(request_id) if isinstance(request_id, str) else None
    except ValueError:
        request = None
    if not request or request.version != 4:
        A.fail("办理请求编号无效，请重新打开人员表单。")
    receipt_id = hashlib.sha256(f"{frappe.session.user}\0{request.hex}".encode()).hexdigest()
    # Passwords and invitation credentials never enter a stored fingerprint.
    public = {k: v for k, v in data.items() if k != "request_id"}
    if data.get("account") is not None:
        public["account"] = {k: v for k, v in data["account"].items() if k not in ("password", "password_confirm")}
    digest = hashlib.sha256(json.dumps(public, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return receipt_id, digest


@frappe.whitelist(methods=["POST"])
def save(data):
    require_staff()
    effects = capture_pending_side_effects()
    try:
        return _save(data)
    except Exception as error:
        # A database savepoint alone does not rewind Frappe's post-commit
        # welcome-mail, notification and webhook callbacks if a caller catches
        # the failure and subsequently commits its own work.
        exc_id = getattr(error, "__frappe_exc_id", None)
        if exc_id:
            effects["message_log"].extend(msg for msg in frappe.local.message_log
                                          if msg.get("__frappe_exc_id") == exc_id)
        discard_side_effects_since(effects)
        raise


@atomic
def _save(data):
    data = A.payload(data, {"request_id", "existing", "account", "employee", "practitioner", "link_employee_account","profile","credential"})
    existing = {k: A.text(v) for k, v in A.payload(data.get("existing", {}), TYPES).items() if v is not None}
    kinds = {"account": ("user", users.INPUT_FIELDS), "employee": ("employee", employees.EDIT),
             "practitioner": ("practitioner", set(staff.EDIT) - {"user_id", "employee"})}
    for key, (identity, fields) in kinds.items():
        if key in data:
            data[key] = A.payload(data[key], fields)
            if not data[key] or identity in existing:
                A.fail("请为每项资料明确选择新建或使用已有档案。")
    if not any(key in data for key in kinds) and len(existing) < 2:
        A.fail("请选择需要建立或关联的人员资料。")
    direct = data.get("link_employee_account", False)
    if type(direct) is not bool or (direct and (
        not (existing.get("user") or "account" in data) or not (existing.get("employee") or "employee" in data)
    )):
        A.fail("绑定人事自助需要同时选择员工档案和个人账号。")

    receipt_id, digest = _request_identity(data.get("request_id"), data)
    # Hold an existing row even before the first receipt exists. Concurrent
    # retries by this operator can only see a fully committed registration.
    frappe.db.get_value("User", frappe.session.user, "name", for_update=True)
    receipt = frappe.db.get_value(RECEIPT, {"name": receipt_id, "owner": frappe.session.user},
                                  ["request_digest", "account", "employee", "practitioner"],
                                  as_dict=True, for_update=True)
    if receipt:
        if receipt.request_digest != digest:
            A.fail("办理资料已变化，请使用新的办理请求。")
        ids = dict(user=receipt.account or None, employee=receipt.employee or None,
                   practitioner=receipt.practitioner or None)
        _read_selected(ids)
        return A.no_store(ids)

    employee=data.get("employee")
    if employee and not employee.get("employee_number") and "employee_number" in employees.fields(employees.EDIT,write=True):
        from frappe.model.naming import make_autoname
        # Existing manually entered codes may predate the naming series.
        for _ in range(100):
            number = make_autoname("YG-.#####")
            if not frappe.db.get_value("Employee", {"employee_number": number}, "name", for_update=True):
                employee = dict(employee, employee_number=number)
                break
        else:
            A.fail("工号编码与既有档案重复，请核对员工编号序列。")
    ids = _create_or_link(existing, data.get("account"), employee, data.get("practitioner"), direct)
    from rehab.personnel_changes import initialize
    initialize(ids,data.get("profile"),data.get("credential"))
    token = recording.set(True)
    try:
        frappe.get_doc(dict(doctype=RECEIPT, request_digest=digest, account=ids["user"],
                            employee=ids["employee"], practitioner=ids["practitioner"])).insert(
            set_name=receipt_id, ignore_permissions=True)
    finally:
        recording.reset(token)
    return A.no_store(ids)
