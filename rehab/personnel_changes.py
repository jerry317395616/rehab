"""Reviewed and versioned personnel actions. Native controllers remain authoritative."""

from datetime import date
import re
import secrets
import frappe
from frappe.utils import today, now_datetime
from frappe.permissions import AUTOMATIC_ROLES
from rehab import (
    personnel_center as C,
    department_profiles,
    department_directory as D,
    personnel_jobs as J,
    medical_staff as M,
    charge_access as A,
)
from rehab.console import console_employees as H
from rehab.console.console_role_permissions import digest
from rehab.role_catalog import JOBS
from rehab.screening_api import atomic

ACTIONS = {
    "profile": "维护人员资料",
    "credential": "维护医务资质",
    "handover": "登记交接",
    "move": "调岗",
    "suspend": "停职",
    "resume": "复职",
    "leave": "离职",
}
PREFIX = "rehab-personnel-action:"
STATUS = {"suspend": "Suspended", "resume": "Active", "leave": "Left"}


def profile(data):
    from rehab.organization_changes import logo

    values = A.payload(data, set(C.TITLES))
    result = {k: logo(v) if k == "photo" else A.text(v, 100, empty=True) for k, v in values.items()}
    if result.get("phone") and not re.fullmatch(r"[0-9+ ()-]{6,32}", result["phone"]):
        A.fail("请检查联系电话。")
    if result.get("employment") and result["employment"] not in (
        "全职",
        "兼职",
        "外聘",
        "实习",
        "其他",
    ):
        A.fail("请核对用工类型。")
    return result


def credential(data):
    entry = A.payload(data, {"name", "number", "scope", "until", "issued"})
    result = {
        k: A.text(entry.get(k), 140, empty=k not in ("name", "number"))
        for k in ("name", "number", "scope", "until", "issued")
    }
    for k in ("until", "issued"):
        if result[k]:
            try:
                result[k] = date.fromisoformat(result[k]).isoformat()
            except ValueError:
                A.fail("请核实资质日期。")
    if result["until"] and result["issued"] > result["until"]:
        A.fail("资质有效期不能早于发证日期。")
    return result


def initialize(ids, details, license_data):
    if not frappe.db.table_exists(C.CHANGE):
        if details or license_data:
            A.fail("人员扩展资料尚未初始化。")
        return
    if details or license_data:
        C.require()
    if details:
        keys = C.profile_names(ids)
        if not keys:
            A.fail("扩展资料须关联员工或医务档案。")
        if ids.get("employee"):
            H.access("write")
            H._checked(ids["employee"], lock=True)
        else:
            M._directory_doc(ids["practitioner"], "write", lock=True)
        merged = {**C.stored(C.PROFILE, keys, True), **profile(details)}
        C.write(C.PROFILE, keys[0], merged)
    if license_data:
        if not ids.get("practitioner"):
            A.fail("请先建立医务档案。")
        M._directory_doc(ids["practitioner"], "write", lock=True)
        key = C.index(ids)["medical_key"]
        entries = C.stored(C.CREDENTIAL, [key], True)
        if entries:
            A.fail("已有资质，请在人员详情中维护。")
        C.write(C.CREDENTIAL, key, [credential(license_data)])
    C.record(ids, "入职或补档", "人员登记", "已核对关联档案。未自动授予专项权限。")


def dependencies(r, s, lock=False):
    """Do not expose private work items through HR. Hidden dependencies also block finalization."""
    blockers = []

    def check(dt, filters, label):
        if frappe.db.get_value(dt, filters, "name", for_update=lock):
            blockers.append(label)

    if r.employee:
        check(
            "Employee", {"reports_to": r.employee, "status": "Active"}, "仍有直属下属，请先调整上级"
        )
        departments = frappe.get_all(
            "Department", filters={"company": r.company, "disabled": 0}, pluck="name"
        )
        if any(
            x.get("manager") == r.employee
            for x in department_profiles.profiles(departments).values()
        ):
            blockers.append("仍担任部门负责人，请在部门管理中交接")
    if r.user:
        for dt, fields, title in (
            (
                "Rehab Treatment Task",
                dict(assigned_to=r.user, status=["in", ["Scheduled", "Accepted"]]),
                "存在预约或未完成治疗，请先改约或交接",
            ),
            (
                "Rehab Assessment Task",
                dict(assigned_to=r.user, status=["in", ["Assigned", "In Progress"]]),
                "存在待办评估，请先交接",
            ),
            (
                "Rehab Order",
                dict(requested_by=r.user, status=["in", ["Draft", "Pending Review"]]),
                "存在草稿或待复核医嘱",
            ),
            (
                "Rehab Order",
                dict(clinical_reviewer=r.user, status="Pending Review"),
                "仍有待本人复核的医嘱",
            ),
            (
                "Rehab Staff Roster Slot",
                dict(therapist=r.user, enabled=1, ends_at=[">=", now_datetime()]),
                "存在当前或未来班次，请先调整排班",
            ),
            (
                "Rehab Therapy Team",
                dict(team_lead=r.user, enabled=1),
                "仍担任治疗组负责人，请先交接",
            ),
            (
                "Rehab Patient Episode",
                dict(responsible_physician=r.user, status="Active"),
                "仍有负责的疗程，请先办理交接",
            ),
            ("Rehab Treatment Execution", dict(actor=r.user, status="Running"), "仍有执行中的治疗"),
        ):
            check(dt, dict(company=r.company, docstatus=["!=", 2], **fields), title)
        from rehab.dispatch_console import counts

        orders = frappe.db.sql(
            """
            SELECT o.name,o.sessions_planned FROM `tabRehab Order` o
            JOIN `tabRehab Assignment Rule` a ON a.rehab_order=o.name
            WHERE a.assigned_to=%s AND a.action='Set' AND o.company=%s
            AND o.end_date>=%s AND o.status='Authorized' AND o.docstatus!=2
            AND NOT EXISTS (SELECT 1 FROM `tabRehab Assignment Rule` b
                WHERE b.rehab_order=o.name AND b.revision>a.revision)
            ORDER BY o.name
        """
            + (" FOR UPDATE" if lock else ""),
            (r.user, r.company, today()),
            as_dict=True,
        )
        if any(counts(doc, lock)["remaining"] for doc in orders):
            blockers.append("仍有已分派且未约完的医嘱，请先改派或交接")
    if r.practitioner:
        check(
            "Patient Encounter",
            dict(company=r.company, practitioner=r.practitioner, docstatus=0),
            "仍有接诊草稿，请完成或办理交接",
        )
    return blockers


def check_identity(r, s):
    # An unreadable binding is never treated as absent.
    if s.employee.user_id and s.employee.user_id != r.user:
        A.fail("需要完整的账号关联查看权限。", frappe.PermissionError)
    if s.medical and s.medical.user_id and s.medical.user_id != r.user:
        A.fail("请核对医务账号。", frappe.PermissionError)
    if frappe.db.exists(M.TYPE, {"employee": r.employee, "name": ["!=", r.practitioner or ""]}):
        A.fail("请先核对完整的医务人员关联。", frappe.PermissionError)
    if r.user and (r.user == frappe.session.user or r.user in ("Guest", "Administrator")):
        A.fail("不允许在人员变动中操作本人或系统内置账号。", frappe.PermissionError)


def account_plan(r, s, action, lock):
    if not r.user or action not in ("suspend", "leave", "resume"):
        return {}, []
    u = s.user
    from rehab.function_access import GRANT
    from rehab.console.console_user_roles import profiles_of

    current = {k.role for k in u.roles} - set(AUTOMATIC_ROLES)
    jobs = current.intersection(JOBS)
    other = current - set(JOBS)
    blocks = []
    if action == "resume":
        return dict(
            summary="复职仅恢复员工在职状态。账号、岗位、专项授权和医务身份须分别复核。"
        ), []
    if frappe.db.get_value(GRANT, {"account": r.user, "enabled": 1}, "name", for_update=lock):
        blocks.append("该账号仍有关联专项授权，需由授权管理员核对并撤销后再办理")
    if frappe.db.exists(
        "Employee", {"user_id": r.user, "name": ["!=", r.employee]}
    ) or frappe.db.exists(M.TYPE, {"user_id": r.user, "name": ["!=", r.practitioner or ""]}):
        blocks.append("账号关联其他员工或医务人员，请先处理跨机构任职")
    if profiles_of(u) or "System Manager" in current or "康复系统管理员" in current:
        blocks.append("存在角色配置或管理岗位，请先交接管理权限")
    if jobs:
        allowed = J.get_jobs(r.user)
        if not allowed["can_edit"] or jobs - set(allowed["selected"]):
            blocks.append("当前账号不能移除该人员的全部康复岗位")
    if other and s.employee.user_id:
        blocks.append("直接关联的员工账号仍有其他应用角色，请先核对人事与账号绑定")
    if not other and u.enabled:
        if not jobs:
            blocks.append("无法确认账号仅用于康复，请先由账号管理员核对停用范围")
        if not A.can("User", "write", u) or (
            frappe.session.user != "Administrator"
            and "enabled" not in A.fields("User", ["enabled"], "write")
        ):
            blocks.append("缺少关联账号启停权限")
    return dict(
        remove=sorted(JOBS[j] for j in jobs),
        disable=bool(not other and u.enabled),
        summary="保留其他应用角色及账号登录"
        if other
        else ("停用专用登录账号" if u.enabled else "账号已停用"),
    ), blocks


def prepare(raw, lock=False):
    data = A.payload(raw, {"key", "action", "version", "reason", "values", "token"})
    action = A.text(data.get("action"))
    if action not in ACTIONS:
        A.fail("请选择有效操作。")
    r = C.resolve(data.get("key"))
    s = C.state(r, lock)
    if data.get("version") != s.version:
        A.fail("人员资料已变化，请重新打开。", frappe.TimestampMismatchError)
    reason = A.text(data.get("reason"), 140)
    values = data.get("values", {})
    lines = []
    blocks = []
    plan = {}
    if action == "profile":
        if not (s.employee or s.medical):
            A.fail("需要员工或医务人员档案。")
        if s.employee:
            H.access("write")
        else:
            M._directory_doc(r.practitioner, "write")
        values = profile(values)
        lines = [C.TITLES[k] for k in values if values[k] != s.profile.get(k, "")]
    elif action == "credential":
        if not s.medical:
            A.fail("需要医务档案。")
        M._directory_doc(r.practitioner, "write")
        values = A.payload(values, {"entries"})
        if not isinstance(values.get("entries"), list) or len(values["entries"]) > 20:
            A.fail("每人最多登记 20 条资质。")
        entries = [credential(x) for x in values["entries"]]
        if len({(x["name"], x["number"].casefold()) for x in entries}) != len(entries):
            A.fail("同类证件编号重复。")
        values = dict(entries=entries)
        if entries != s.credentials:
            lines = [f"资质记录 {len(s.credentials)} 条 → {len(entries)} 条"]
    else:
        if not s.employee:
            A.fail("需要在职员工档案。")
        H.access("write")
        check_identity(r, s)
        if action != "handover":
            blocks = dependencies(r, s, lock)
        if action == "handover":
            values = A.payload(values, {"recipient", "note"})
            recipient = H._checked(A.text(values.get("recipient")), lock=lock)
            if (
                recipient.name == r.employee
                or recipient.company != r.company
                or recipient.status != "Active"
            ):
                A.fail("请选择同机构其他在职员工。")
            values = dict(recipient=recipient.name, note=A.text(values.get("note"), 140))
            lines = [
                f"交接接收人 {recipient.name}",
                "交接内容 " + values["note"],
                "仅记录交接，不转移原单据责任或解除业务阻断",
            ]
        elif action == "move":
            if s.employee.status != "Active":
                A.fail("仅在职员工可调岗。")
            values = A.payload(values, {"department", "medical_department", "designation"})
            dest = A.text(values.get("department"))
            target = D._department(dest, write=True, lock=lock)
            if target.company != r.company or target.disabled:
                A.fail("请选择同机构启用的部门。")
            if r.department and r.department != dest:
                D._department(r.department, write=True, lock=lock)
            if dest != r.department:
                lines.append(f"组织部门 {r.department or '未分配'} → {dest}")
            if "designation" in values:
                value = A.text(values["designation"])
                H._allowed_source("Designation", value, select=True)
                if s.employee.designation != value:
                    lines.append(f"职务调整为 {value}")
            if s.medical:
                from rehab.personnel_directory import mapped_departments

                med = A.text(values.get("medical_department"))
                if med != r.medical_department:
                    M._directory_doc(r.practitioner, "write")
                    A.checked("Medical Department", med)
                    lines.append(f"医疗科室 {r.medical_department} → {med}")
                choices = mapped_departments(r.company, dest)
                if choices and med not in {x["value"] for x in choices}:
                    A.fail("医疗科室不属于目标部门。")
                if not choices and D.links.configured(r.company):
                    A.fail("请先配置或核对目标部门的医疗科室关联权限。")
                D.links.assert_scope(r.company, med)
            elif values.get("medical_department"):
                A.fail("没有医务人员档案。")
        else:
            values = A.payload(values, {"date"} if action == "leave" else set())
            if s.employee.status not in (
                ("Suspended", "Inactive")
                if action == "resume"
                else ("Active", "Suspended")
                if action == "leave"
                else ("Active",)
            ):
                A.fail("员工状态已变化或不支持该操作。")
            if not H._caps(s.employee)["can_status"]:
                A.fail("缺少人事状态或关联账号权限。", frappe.PermissionError)
            if action == "resume":
                blocks = []
            if action == "leave":
                end = A.text(values.get("date"), 10)
                if H._date(end) > today() or end < str(s.employee.date_of_joining):
                    A.fail("离职日期须在入职日期与今天之间。")
            lines = ["员工状态调整为" + dict(suspend="停职", resume="在职", leave="离职")[action]]
            if action == "leave":
                lines.append("离职日期 " + end)
            if action != "resume" and s.medical and s.medical.status == "Active":
                M.preview_status(r.practitioner)
                lines.append("停用医务身份，保留历史记录")
            plan, limits = account_plan(r, s, action, lock)
            blocks += limits
            if plan:
                lines.append(plan["summary"])
                if plan.get("remove"):
                    lines.append("移除康复岗位：" + "、".join(plan["remove"]))
    if not lines:
        A.fail("没有需要保存的变更。")
    fingerprint = digest(
        [
            frappe.session.user,
            frappe.session.sid,
            r.key,
            s.version,
            action,
            values,
            plan,
            blocks,
            reason,
            lines,
        ]
    )
    return frappe._dict(
        row=r,
        state=s,
        action=action,
        items_data=values,
        reason=reason,
        lines=lines,
        blocked=blocks,
        plan=plan,
        stamp=fingerprint,
    )


@frappe.whitelist(methods=["POST"])
def preview(data):
    x = prepare(data)
    token = secrets.token_hex(32) if not x.blocked else ""
    if token:
        frappe.cache.set_value(PREFIX + token, x.stamp, expires_in_sec=300)
    return A.no_store(
        dict(
            token=token,
            blocked=x.blocked,
            lines=x.lines,
            action=ACTIONS[x.action],
            person=x.row.display_name,
        )
    )


@frappe.whitelist(methods=["POST"])
@atomic
def confirm(data):
    x = prepare(data, True)
    token = A.text((frappe.parse_json(data) if isinstance(data, str) else data).get("token"), 64)
    if x.blocked or frappe.cache.get_value(PREFIX + token, use_local_cache=False) != x.stamp:
        A.fail("预览已过期或人员信息已变化，请重新核对。", frappe.TimestampMismatchError)
    r, s, v = x.row, x.state, x.items_data
    if x.action == "profile":
        C.write(C.PROFILE, C.profile_names(r)[0], dict(s.profile, **v))
    elif x.action == "credential":
        C.write(C.CREDENTIAL, C.index(r)["medical_key"], v["entries"])
    elif x.action == "move":
        dest = v["department"]
        if dest != r.department:
            if r.department:
                D.transfer(
                    dict(
                        employee=r.employee,
                        modified=str(s.employee.modified),
                        source=r.department,
                        destination=dest,
                        reason=x.reason,
                    )
                )
            else:
                H.save(
                    dict(
                        name=r.employee,
                        modified=str(s.employee.modified),
                        values=dict(department=dest),
                    )
                )
        if v.get("designation"):
            H.save(
                dict(
                    name=r.employee,
                    modified=str(frappe.db.get_value("Employee", r.employee, "modified")),
                    values=dict(designation=v["designation"]),
                )
            )
        if s.medical and r.medical_department != v["medical_department"]:
            M.save(
                dict(
                    name=r.practitioner,
                    modified=str(s.medical.modified),
                    values=dict(department=v["medical_department"]),
                )
            )
    elif x.action in STATUS:
        if s.medical and x.action != "resume" and s.medical.status == "Active":
            M.set_status(
                dict(
                    name=r.practitioner,
                    status="Disabled",
                    modified=str(s.medical.modified),
                    confirmed=True,
                )
            )
        # The reviewed plan owns the login transition. Native Employee.update_user_status
        # would otherwise silently reactivate a disabled user on reinstatement.
        H._set_status(
            dict(
                name=r.employee,
                status=STATUS[x.action],
                relieving_date=v.get("date"),
                modified=str(s.employee.modified),
                account_modified=str(s.user.modified) if s.user else None,
                confirmed=True,
            ),
            sync_account=False,
        )
        if x.plan.get("disable"):
            doc = frappe.get_doc("User", r.user, for_update=True)
            doc.check_permission("write")
            if doc.enabled:
                doc.enabled = 0
                doc.save()
        if x.plan.get("remove"):
            current = J.get_jobs(r.user)
            J.save_jobs(
                dict(
                    user=r.user,
                    modified=current["modified"],
                    roles=[],
                    confirm_loss_of_desk_access=True,
                )
            )
    C.record(r, ACTIONS[x.action], x.reason, "；".join(x.lines))
    frappe.cache.delete_value(PREFIX + token)
    return A.no_store(dict(saved=True))
