"""Six-job console. Native row, field, module and account permissions remain authoritative."""

import json
import secrets

import frappe
from frappe.query_builder.terms import NamedParameterWrapper
from frappe.utils import getdate, today

from rehab import (
    charge_access as A,
    console_job_roles as jobs,
    personnel_directory as directory,
    personnel_jobs as personnel,
)
from rehab.console import (
    console_permission_policy as policy,
    console_role_management as management,
    console_role_permissions as perms,
    console_user_roles as native,
)
from rehab.console.console_roles import require_reader, get_readable_role
from rehab.function_access import GRANT
from rehab.role_audit import aggregate
from rehab import role_scope as scopes_api
from rehab.role_catalog import JOBS, PHYSICIAN, THERAPIST, FUNCTIONS, LEAD
from rehab.role_templates import ADMIN, template
from rehab.screening_api import atomic

LOG = "Rehab Role Change"
SPECIAL = (
    "Rehab Clinical Reviewer",
    "Rehab Chart Reviewer",
    "Rehab Refund Reviewer",
    "Rehab Auditor",
    "Rehab Audit Exporter",
    "Rehab Report Exporter",
    "Rehab Report Detail Exporter",
)


def _require(role=None, people=False):
    require_reader()
    if frappe.session.user != "Administrator" and not {ADMIN, "System Manager"}.intersection(
        frappe.get_roles()
    ):
        A.fail("当前账号无权管理康复岗位。", frappe.PermissionError)
    if people and not _people_rights():
        A.fail("缺少人员目录或用户岗位读取权限。", frappe.PermissionError)
    if role is not None:
        jobs._check(role)
        return get_readable_role(role)


def _people_rights():
    rights = directory._read_rights()
    return rights if rights["can_read_user"] and native.access()["can_view"] else None


def _visible():
    rows = jobs._list(1, 6, "", None, None, "role_name", "ascend")["data"]
    return {r["name"]: r for r in rows}


def _grants_allowed():
    return (
        frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()
    ) and A.can(GRANT, "read")


def _summary(visible, rights):
    collector = NamedParameterWrapper()
    accounts = directory._queries(
        {**rights, "can_read_employee": False, "can_read_practitioner": False}, collector
    )[0]
    args = collector.get_parameters()
    args["jobs"] = tuple(visible)
    return frappe.db.sql(
        f"""WITH staff AS ({accounts}), bindings AS (
        SELECT DISTINCT r.role, s.name as account, s.full_name
        FROM staff s JOIN `tabHas Role` r ON r.parent=s.name AND r.parenttype='User'
        WHERE r.role in %(jobs)s
        AND NOT EXISTS (SELECT 1 FROM `tabHas Role` pr WHERE pr.parenttype='User' AND pr.parent=s.name AND pr.role='Patient')
    ), ranked AS (
        SELECT *, COUNT(*) OVER (PARTITION BY role) AS amount,
        ROW_NUMBER() OVER (PARTITION BY role ORDER BY full_name, account) AS pos FROM bindings
    ) SELECT role, amount, full_name, (SELECT COUNT(DISTINCT account) FROM bindings) AS people
        FROM ranked WHERE pos<=4 ORDER BY role,pos""",
        args,
        as_dict=True,
    )


def _matrix(visible):
    authority = policy.authority()
    if not authority["supervisor"] and not authority["view_modules"]:
        return {}
    needed = {f["doctype"] for r in visible for f in template(r)["features"]}
    permitted = {
        o.name
        for o in policy.allowed_doctypes(authority)
        if o.name in needed and not perms.is_module_disabled(o.module)
    }
    if not permitted:
        return {}
    rules = {dt: {"DocPerm": [], "Custom DocPerm": []} for dt in permitted}
    for table in ("DocPerm", "Custom DocPerm"):
        for row in frappe.get_all(table, filters={"parent": ["in", list(permitted)]}, fields="*"):
            rules[row.parent][table].append(row)
    return {name: perms.effective(rows) for name, rows in rules.items()}


def _status(role, matrix):
    info = template(role)
    for feature in info["features"]:
        rows = matrix.get(feature["doctype"])
        if rows is None:
            feature["missing"] = None
            continue
        base = [r for r in rows if r.role == role and not r.permlevel]
        feature["missing"] = [k for k in feature["required"] if not any(r.get(k) for r in base)]
        feature["owner"] = [
            k
            for k in feature["required"]
            if any(r.get(k) for r in base) and not any(r.get(k) and not r.if_owner for r in base)
        ]
    return info


@frappe.whitelist(methods=["GET"])
def overview():
    _require()
    visible, rights = _visible(), _people_rights()
    matrix = _matrix(visible)
    stats = _summary(visible, rights) if visible and rights else []
    options = (
        {r["name"] for r in personnel._options()}
        if rights and native.access()["can_edit"]
        else set()
    )
    items = []
    for key, label in JOBS.items():
        if key not in visible:
            continue
        samples = [s for s in stats if s.role == key]
        info = _status(key, matrix)
        items.append(
            dict(
                name=key,
                label=label,
                disabled=bool(visible[key].get("disabled")),
                editable=management.actions(management.role_doc(key), management.access())[
                    "can_edit"
                ],
                can_assign=key in options,
                members=(int(samples[0].amount) if samples else 0) if rights else None,
                names=[s.full_name for s in samples if s.full_name],
                data_limit=scopes_api.latest(key)[1]["mode"],
                **info,
            )
        )
    return A.no_store(
        dict(
            jobs=items,
            people=(int(stats[0].people) if stats else 0) if rights else None,
            can_special=bool(rights and _grants_allowed()),
            can_permissions=policy.capabilities()["can_view"],
        )
    )


def _directory(role="", mode="all", keyword="", current=1, page_size=20, account=""):
    _require(role or None, people=True)
    if mode not in ("members", "candidates", "all") or (mode != "all" and not role):
        A.fail("请选择有效的成员范围。")
    size = A.integer(page_size, 1, 50)
    offset = (A.integer(current, 1, 1000000) - 1) * size
    keyword = A.text(keyword, 120, empty=True)
    collector = NamedParameterWrapper()
    sql = directory._directory_sql(*directory._queries(directory._read_rights(), collector))
    args = collector.get_parameters()
    args.update(role=role, account=account, limit=size, offset=offset)
    where = [
        "p.user IS NOT NULL",
        "NOT EXISTS (SELECT 1 FROM `tabHas Role` h WHERE h.parent=p.user AND h.parenttype='User' AND h.role='Patient')",
    ]
    if account:
        where.append("p.user=%(account)s")
    if mode != "all":
        where.append(
            ("NOT " if mode == "candidates" else "")
            + "EXISTS (SELECT 1 FROM `tabHas Role` h WHERE h.parent=p.user AND h.parenttype='User' AND h.role=%(role)s)"
        )
    if keyword:
        args["kw"] = A.like(keyword)
        where.append(
            "("
            + " OR ".join(
                f"p.{f} LIKE %(kw)s"
                for f in (
                    "display_name",
                    "full_name",
                    "user",
                    "username",
                    "employee",
                    "employee_number",
                    "department",
                    "medical_department",
                    "company",
                )
            )
            + ")"
        )
    sql += (
        ", matched AS (SELECT p.*,ROW_NUMBER() OVER (PARTITION BY p.user ORDER BY p.`key`) AS pos,COUNT(*) OVER (PARTITION BY p.user) AS matches FROM people p WHERE "
        + " AND ".join(where)
        + ") "
    )
    rows = frappe.db.sql(
        sql
        + "SELECT * FROM matched WHERE pos=1 ORDER BY display_name,user LIMIT %(limit)s OFFSET %(offset)s",
        args,
        as_dict=True,
    )
    total = frappe.db.sql(sql + "SELECT COUNT(*) FROM matched WHERE pos=1", args)[0][0]
    visible = _visible()
    assignments = (
        frappe.get_all(
            "Has Role",
            filters={
                "parenttype": "User",
                "parent": ["in", [r.user for r in rows]],
                "role": ["in", list(visible)],
            },
            fields=["parent", "role"],
        )
        if rows and visible
        else []
    )
    for row in rows:
        for key in ("employee_name", "practitioner_name", "full_name", "pos"):
            row.pop(key, None)
        row["jobs"] = [
            key for key in JOBS if any(a.parent == row.user and a.role == key for a in assignments)
        ]
    return dict(data=rows, total=total)


@frappe.whitelist(methods=["GET"])
def people(role="", mode="all", keyword="", current=1, page_size=20):
    return A.no_store(_directory(role, mode, keyword, current, page_size))


def _person(user):
    user = A.text(user)
    found = _directory(account=user)["data"]
    if not found:
        A.fail("该账号不在可管理的人员范围内。", frappe.PermissionError)
    return found[0]


def _special_rows(user):
    if not _grants_allowed():
        return []
    visible = A.fields(
        GRANT, ["account", "function_key", "valid_until", "enabled", "grant_company"]
    )
    if len(visible) != 5:
        return []
    entries = A.query(
        GRANT,
        filters={"account": user, "function_key": ["in", SPECIAL]},
        fields=["name", *visible],
        limit=None,
    )
    from rehab.rehab.doctype.rehab_individual_authorization.rehab_individual_authorization import (
        assigned_functions,
    )

    active = assigned_functions(user, include_scoped=True)
    result = []
    for key in SPECIAL:
        row = next((r for r in entries if r.function_key == key), None)
        if not row and frappe.db.exists(GRANT, {"account": user, "function_key": key}):
            continue
        result.append(
            dict(
                key=key,
                label=FUNCTIONS[key],
                enabled=bool(row and row.enabled),
                active=key in active,
                company=(row.grant_company or "") if row else "",
                expired=bool(row and row.enabled and row.valid_until and str(row.valid_until) < today()),
                expires_soon=bool(
                    row
                    and row.enabled
                    and row.valid_until
                    and today() <= str(row.valid_until) <= str(frappe.utils.add_days(today(), 14))
                ),
                until=str(row.valid_until) if row and row.valid_until else "",
                can_edit=user != frappe.session.user and A.can(GRANT, "write" if row else "create"),
            )
        )
    return result


@frappe.whitelist(methods=["GET"])
def diagnose(user, company="", department="", relation="self"):
    from rehab import role_policy as P

    person = _person(user)
    doc, _ = personnel._target(person.user)
    visible = _visible()
    matrix = _matrix(visible)
    issues = []
    if not doc.enabled:
        issues.append("账号未启用，请在人员管理中核对账号状态。")
    if doc.user_type != "System User":
        issues.append("该账号没有工作台访问类型，请核对桌面岗位。")
    if not person.jobs:
        issues.append("没有可见的康复岗位，请核对人员授权。")
    if person.matches > 1:
        issues.append("账号对应多条可见人员资料，请核对员工和医务人员关联。")
    if not person.employee or person.employee_status != "Active":
        issues.append("未查到可见的在职员工，请核对员工绑定及人员目录权限。")
    if native.profiles_of(doc):
        issues.append("该账号由角色配置统一维护，不能直接增减岗位。")
    active = set(frappe.get_roles(person.user))
    checks = []
    for key in person.jobs:
        if key not in active or visible[key].get("disabled"):
            issues.append(JOBS[key] + "未生效，请核对岗位启用状态。")
        if key in (PHYSICIAN, THERAPIST, LEAD):
            if (
                not person.practitioner
                or person.practitioner_status != "Active"
                or not person.medical_department
                or not person.company
            ):
                issues.append(
                    JOBS[key] + "未查到完整的在用医务人员、机构和医疗科室关联，请在人员管理中核对。"
                )
            elif key == PHYSICIAN and person.kind != "Doctor":
                issues.append("开单医师需要绑定医生类型的医务人员。")
        info = _status(key, matrix)
        rule = scopes_api.latest(key)[1]
        info["limit"] = rule["mode"]
        if rule["mode"] != scopes_api.MODES[0] and not scopes_api.resolve(
            person.user, rule, scopes_api.identity(person.user)
        ):
            issues.append(JOBS[key] + "未匹配到有效数据范围，请核对员工、机构和医疗科室映射。")
        for feature in info["features"]:
            if feature["missing"] is not None:
                feature["uncovered"] = [
                    right
                    for right in feature["required"]
                    if not any(
                        r.role in active and not r.permlevel and r.get(right)
                        for r in matrix[feature["doctype"]]
                    )
                ]
                feature["sources"] = {
                    r: [
                        JOBS[n]
                        for n in person.jobs
                        if n in active
                        and any(
                            row.role == n and not row.permlevel and row.get(r)
                            for row in matrix[feature["doctype"]]
                        )
                    ]
                    for r in feature["required"]
                }
        checks.append(dict(name=key, label=JOBS[key], **info))
    scopes = []
    if LEAD in person.jobs and person.employee:
        from rehab import department_directory as departments

        if departments.admin() and A.can("Department", "read") and departments.allowed_staff():
            for node in departments.directory()["nodes"]:
                profile = node.get("profile", {})
                if not node.get("disabled") and profile.get("manager") == person.employee:
                    mode = profile.get("scope") or "本部门"
                    if mode == "指定部门":
                        mode += " · " + ("、".join(profile.get("managed", [])) or "无可见部门")
                    scopes.append(dict(kind="Directory", value=node.name, applies=mode))
    if (
        A.can("User Permission", "read")
        and len(A.fields("User Permission", ["user", "allow", "for_value", "applicable_for"])) == 4
    ):
        for row in A.query(
            "User Permission",
            fields=["allow", "for_value", "applicable_for"],
            filters={
                "user": person.user,
                "allow": ["in", ["Company", "Department", "Medical Department"]],
            },
            limit=None,
        ):
            if A.can(row.allow, "read") and A.query(
                row.allow, filters={"name": row.for_value}, fields=["name"], limit=1
            ):
                scopes.append(dict(kind=row.allow, value=row.for_value, applies=row.applicable_for))
    companies, departments = P._choices("Company"), P._choices("Medical Department")
    if (
        (company and company not in companies)
        or (department and department not in departments)
        or relation not in ("self", "other")
    ):
        A.fail("请在可见的机构、科室内选择场景。", frappe.PermissionError)
    actions = _diagnostic_checks(person, active, matrix)
    if company or department or relation != "self":
        from rehab.role_scenario import evaluate

        evaluate(actions, person, active, company, department, relation)
    special = _special_rows(person.user)
    # A readable but unassigned function has its own inactive row.
    visibility = "full" if len(special) == len(SPECIAL) else "partial" if special else "unavailable"
    return A.no_store(
        dict(
            scenario=dict(companies=companies, departments=departments),
            person=person,
            issues=issues,
            checks=checks,
            scopes=scopes,
            special=special,
            special_visibility=visibility,
            companies=[
                r.name for r in A.query("Company", fields=["name"], limit=None, order_by="name")
            ]
            if _grants_allowed() and A.can("Company", "read")
            else [],
            actions=actions,
        )
    )


def record(job, event, snapshot, account=None, reason=""):
    frappe.get_doc(
        dict(
            doctype=LOG,
            name=frappe.generate_hash(length=24),
            job=job,
            event=event,
            account=account,
            reason=reason,
            snapshot=json.dumps(snapshot, default=str, ensure_ascii=False),
        )
    ).db_insert()


def _work(user, role):
    tasks = {
        THERAPIST: [
            ("Rehab Treatment Task", "assigned_to", ["Scheduled", "Accepted"], "待办治疗"),
            ("Rehab Assessment Task", "assigned_to", ["Assigned", "In Progress"], "待办评估"),
        ],
        PHYSICIAN: [("Rehab Order", "requested_by", ["Draft", "Pending Review"], "待办医嘱")],
    }
    result = []
    for dt, field, statuses, title in tasks.get(role, []):
        if not A.can(dt, "read") or len(A.fields(dt, [field, "status"])) != 2:
            result.append(title + "无权核对")
            continue
        if A.query(dt, fields=["name"], filters={field: user, "status": ["in", statuses]}, limit=1):
            result.append("有" + title + "，请先交接")
    return result


def _member(data, lock):
    role = A.text(data.get("role"))
    job = _require(role, people=True)
    users = data.get("users")
    if (
        not isinstance(users, list)
        or not 1 <= len(users) <= 20
        or any(not isinstance(u, str) or u != u.strip() for u in users)
        or len(set(users)) != len(users)
    ):
        A.fail("请选择 1 至 20 个不同的人员账号。")
    adding = data["action"] == "add"
    if lock:
        job = get_readable_role(role, for_update=True)
    if job.disabled or role not in {r["name"] for r in personnel._options()}:
        A.fail("当前账号不能分配该岗位或岗位已停用。", frappe.PermissionError)
    changes = []
    visible = set(_visible())
    for user in sorted(users):
        doc, rights = personnel._target(A.text(user), lock=lock)
        if (
            doc.name == frappe.session.user
            or native.profiles_of(doc)
            or not native.editable(doc, rights)
        ):
            A.fail("不能修改本人、角色配置托管或无权维护的账号。", frappe.PermissionError)
        doc.check_permission("write")
        current = {r.role for r in doc.roles}
        if current.intersection(JOBS) - visible:
            A.fail("此账号含不可见岗位，请交由系统权限管理员办理。", frappe.PermissionError)
        if "Patient" in current or (adding and not doc.enabled):
            A.fail("不能给患者或已停用账号分配岗位。")
        if adding == (role in current):
            A.fail("成员关系已变化，请刷新列表后重新选择。")
        before = [k for k in JOBS if k in current]
        after = [k for k in JOBS if (k in current and k != role) or (k == role and adding)]
        warnings = [] if adding else _work(doc.name, role)
        if not adding:
            for row in list(doc.roles):
                if row.role == role:
                    doc.remove(row)
            if doc.user_type == "System User" and not doc.has_desk_access():
                warnings.append("移除后将失去桌面访问")
        changes.append(
            dict(
                user=doc.name,
                modified=str(doc.modified),
                before=before,
                after=after,
                warnings=warnings,
            )
        )
    return dict(role=role, version=str(job.modified), changes=changes)


def _special(data, lock):
    user = A.text(data.get("user"))
    key = A.text(data.get("key"))
    if key not in SPECIAL or user == frappe.session.user or not _grants_allowed():
        A.fail("专项授权需由系统权限管理员为其他人员办理。", frappe.PermissionError)
    doc, _ = personnel._target(user, lock=lock)
    current = next((s for s in _special_rows(user) if s["key"] == key), None)
    if not current or not current["can_edit"]:
        A.fail("无权维护此项授权。", frappe.PermissionError)
    name = frappe.db.get_value(GRANT, {"account": user, "function_key": key}, "name")
    grant = A.checked(GRANT, name, "write", lock=lock) if name else None
    enabled = data["action"] == "grant"
    company = A.text(data.get("company"), empty=True) if enabled else current["company"]
    if enabled and company:
        A.checked("Company", company)
        if key not in ("Rehab Refund Reviewer", "Rehab Clinical Reviewer", "Rehab Chart Reviewer"):
            A.fail("该专项仅适用已有业务范围。")
        if key == "Rehab Refund Reviewer":
            if not frappe.db.exists(
                "User Permission",
                {
                    "allow": "Company",
                    "for_value": company,
                    "user": user,
                    "apply_to_all_doctypes": 1,
                },
            ) and not frappe.db.exists(
                "User Permission",
                {
                    "allow": "Company",
                    "for_value": company,
                    "user": user,
                    "applicable_for": "Sales Invoice",
                },
            ):
                A.fail("该账号缺少此机构的收费单用户权限。")
        else:
            from rehab.medical_staff import doctor_account

            if not doctor_account(user, company):
                A.fail("该机构内未找到有效的医师档案。")
    if enabled and key == "Rehab Chart Reviewer" and not company:
        A.fail("请指定病历审核机构。")
    end = A.text(data.get("until"), 10, empty=True)
    if enabled:
        if (
            not doc.enabled
            or doc.user_type != "System User"
            or not any(r.role in JOBS for r in doc.roles)
        ):
            A.fail("请先核对账号启用状态及康复岗位。")
        if key in (
            "Rehab Clinical Reviewer",
            "Rehab Chart Reviewer",
        ) and PHYSICIAN not in frappe.get_roles(user):
            A.fail("临床复核须由开单医师办理。")
        if not end or str(getdate(end)) != end or end < today():
            A.fail("请选择今天或以后的截止日期。")
    else:
        end = current["until"]
    if current["enabled"] == enabled and current["until"] == end and current["company"] == company:
        A.fail("专项授权未发生变化。")
    return dict(
        user=user,
        key=key,
        label=FUNCTIONS[key],
        modified=str(doc.modified),
        grant=name,
        version=str(grant.modified) if grant else "",
        before=dict(enabled=current["enabled"], until=current["until"], company=current["company"]),
        after=dict(enabled=enabled, until=end, company=company),
    )


def _prepare(data, lock=False):
    raw = A.payload(
        data,
        {
            "action",
            "role",
            "users",
            "user",
            "key",
            "until",
            "company",
            "reason",
            "token",
            "restore",
        },
    )
    _require(people=True)
    action = A.text(raw.get("action"))
    reason = A.text(raw.get("reason"), 300)
    if action in ("add", "remove"):
        change = _member(
            A.payload(raw, {"action", "role", "users", "reason", "token", "restore"}), lock
        )
    elif action in ("grant", "revoke"):
        change = _special(
            A.payload(
                raw, {"action", "user", "key", "until", "company", "reason", "token", "restore"}
            ),
            lock,
        )
    else:
        A.fail("不支持的操作。")
    if raw.get("restore"):
        _check_reversal(A.text(raw["restore"]), action, change)
    preview = dict(action=action, reason=reason, restore=raw.get("restore"), **change)
    fingerprint = perms.digest([frappe.session.user, frappe.session.sid, preview])
    return raw.get("token"), preview, fingerprint


@frappe.whitelist(methods=["POST"])
def preview(data):
    _, result, fingerprint = _prepare(data)
    token = secrets.token_hex(32)
    frappe.cache.set_value("rehab-job:" + token, fingerprint, expires_in_sec=300)
    return A.no_store(dict(token=token, **result))


@frappe.whitelist(methods=["POST"])
@atomic
@aggregate
def apply_change(data):
    token, result, fingerprint = _prepare(data, True)
    if (
        not isinstance(token, str)
        or len(token) != 64
        or frappe.cache.get_value("rehab-job:" + token, use_local_cache=False) != fingerprint
    ):
        A.fail("预览已过期或授权已变化，请重新核对。", frappe.TimestampMismatchError)
    action = result["action"]
    if action in ("add", "remove"):
        for item in result["changes"]:
            editable = {r["name"] for r in personnel._options()}
            personnel.save_jobs(
                dict(
                    user=item["user"],
                    modified=item["modified"],
                    roles=[k for k in item["after"] if k in editable],
                    confirm_loss_of_desk_access=True,
                )
            )
            record(
                result["role"],
                "添加成员" if action == "add" else "移除成员",
                dict(**item, restore=result["restore"]),
                item["user"],
                result["reason"],
            )
    else:
        doc = frappe.get_doc(GRANT, result["grant"]) if result["grant"] else frappe.new_doc(GRANT)
        doc.update(
            dict(
                account=result["user"],
                function_key=result["key"],
                enabled=int(result["after"]["enabled"]),
                valid_until=result["after"]["until"] or None,
                grant_company=result["after"]["company"] or None,
                reason=result["reason"],
            )
        )
        doc.save()
        record(
            "",
            "专项授权" if action == "grant" else "撤销专项",
            result,
            result["user"],
            result["reason"],
        )
    frappe.cache.delete_value("rehab-job:" + token)
    return A.no_store(dict(saved=len(result.get("changes", [1]))))


@frappe.whitelist(methods=["GET"])
def history(role="", user="", current=1, actor="", account="", date_from="", date_to="", risk=""):
    return _history(role, user, current, actor, account, date_from, date_to, risk)


def _history(
    role="",
    user="",
    current=1,
    actor="",
    account="",
    date_from="",
    date_to="",
    risk="",
    *,
    exporting=False,
):
    from rehab import role_history as H, role_policy as P

    filters = H.filters_for(actor, account, date_from, date_to, risk)
    _require(role or None, people=True)
    if role:
        job = get_readable_role(role)
        if (
            not management.actions(job, management.access())["can_edit"]
            and not policy.authority()["supervisor"]
        ):
            A.fail("无权查看此岗位的操作记录。", frappe.PermissionError)
    if user:
        filters["account"] = _person(user).user
    if role:
        filters["job"] = role
    page = A.integer(current, 1, 100000)
    visible = _visible()
    supervisor = policy.authority()["supervisor"]
    if not role and not supervisor:
        rights = management.access()
        visible = {
            k: v
            for k, v in visible.items()
            if management.actions(get_readable_role(k), rights)["can_edit"]
        }
    special = _grants_allowed()
    if not special and not role:
        if not visible:
            A.fail("无可查看的岗位记录。", frappe.PermissionError)
        filters["job"] = ["in", [*visible, ""]]
    allowed = (
        {
            r.name
            for r in policy.allowed_doctypes(policy.authority())
            if not perms.is_module_disabled(r.module)
        }
        if policy.capabilities()["can_view"]
        else set()
    )
    output = []
    start = 0 if exporting else (page - 1) * 20
    limit = 500 if exporting else 20
    views = {}
    accounts = {}
    seen = 0
    for row in H.rows(filters):
        if row.job and row.job not in visible:
            continue
        if (
            not row.job
            and not special
            and not (row.event == "审计导出" and row.owner == frappe.session.user)
        ):
            continue
        if row.account:
            if row.account not in accounts:
                try:
                    directory.require_staff_account(row.account)
                    accounts[row.account] = True
                except frappe.PermissionError:
                    accounts[row.account] = False
            if not accounts[row.account]:
                continue
        snapshot = json.loads(row.pop("snapshot"))
        row["high"] = H.high(row)
        if risk == "high" and not row.high:
            continue
        if row.event == "业务权限":
            if any(r["doctype"] not in allowed for r in snapshot):
                continue
            if jobs._restricted():
                try:
                    jobs._check_permission_objects([r["doctype"] for r in snapshot])
                except frappe.PermissionError:
                    continue
            row["changes"] = snapshot
        elif row.event == "单据权限":
            if snapshot["doctype"] not in allowed:
                continue
            if jobs._restricted():
                try:
                    jobs._check_permission_objects([snapshot["doctype"]])
                except frappe.PermissionError:
                    continue
            row["individual_rule"] = snapshot
        elif row.event == "岗位模板":
            if not allowed:
                continue
            row["count"] = len(set(snapshot["rules"]).intersection(allowed))
        elif row.event == "数据权限":
            if row.job not in views:
                views[row.job] = P.scope(row.job)
            view = views[row.job]
            limits = {
                k: P._scope_view(snapshot[k], view["companies"], view["departments"])
                for k in ("before", "after")
            }
            row["scope"] = {k: v["mode"] for k, v in limits.items()}
            row["limits"] = limits
            row["can_restore"] = bool(
                view["can_edit"]
                and row.name == view["version"]
                and not any(v.get("restricted") for v in limits.values())
            )
        elif row.event == "审计导出":
            if not supervisor and row.owner != frappe.session.user:
                continue
            row["count"] = snapshot["count"]
            row["digest"] = snapshot["digest"]
        elif row.event == "岗位设置":
            row["settings"] = snapshot
        elif not row.job:
            row["special"] = dict(
                label=snapshot["label"],
                key=snapshot.get("key"),
                before=snapshot["before"],
                after=snapshot["after"],
            )
        else:
            row["before"] = [JOBS[k] for k in snapshot["before"] if k in visible]
            row["after"] = [JOBS[k] for k in snapshot["after"] if k in visible]
        row["restore"] = snapshot.get("restore") if isinstance(snapshot, dict) else None
        seen += 1
        if seen > start:
            output.append(row)
            if len(output) > limit:
                break
    return A.no_store(
        dict(data=output[:limit], more=len(output) > limit, can_export=H.can_export())
    )


def _check_reversal(name, action, change):
    row = frappe.db.get_value(LOG, name, ["account", "job", "event", "snapshot"], as_dict=True)
    if not row or not row.account:
        A.fail("未找到可恢复的授权记录。", frappe.PermissionError)
    state = json.loads(row.snapshot)
    if action in ("add", "remove"):
        if (
            row.job != change["role"]
            or len(change["changes"]) != 1
            or row.account != change["changes"][0]["user"]
        ):
            A.fail("恢复记录与人员岗位不匹配。", frappe.PermissionError)
        if row.event != ("添加成员" if action == "remove" else "移除成员"):
            A.fail("仅允许撤回原成员操作。")
        if set(change["changes"][0]["before"]) != set(state["after"]):
            A.fail("此人的岗位已发生变化，请重新核对。")
    else:
        if row.job or row.account != change["user"] or state.get("key") != change["key"]:
            A.fail("恢复记录与专项授权不匹配。", frappe.PermissionError)
        if change["before"] != {"company": "", **state["after"]}:
            A.fail("专项授权已发生变化，请重新核对。")
        expected = {"company": "", **state["before"]}
        if change["after"]["enabled"] != expected["enabled"] or (
            expected["enabled"] and change["after"] != expected
        ):
            A.fail("仅可恢复历史有效授权。已过期或长期授权请重新办理。")


def _diagnostic_checks(person, active, matrix):
    from rehab.role_catalog import BILLING, BOOKING
    from rehab import medical_staff

    result = []

    def check(role, title, dt, rights, extra="", fields=()):
        if role not in person.jobs:
            return
        notes = []
        if not person.get("user_enabled") or person.user_type != "System User":
            notes.append("请核对账号启用状态和工作台访问")
        if role not in active:
            notes.append("岗位未生效")
        if extra:
            notes.append(extra)
        if dt not in matrix:
            notes.append("未获该业务对象的检查权限")
        else:
            rows = [r for r in matrix[dt] if r.role in active]
            for right in rights.split():
                base = [r for r in rows if not r.permlevel and r.get(right)]
                label = dict(read="查看", create="新增", submit="提交", write="修改").get(
                    right, right
                )
                if not base:
                    notes.append("缺少" + label + "权限")
                elif all(r.if_owner for r in base):
                    notes.append(label + "仅限创建者")
            for field, label in fields:
                meta = frappe.get_meta(dt).get_field(field)
                if not meta or not any(
                    int(r.permlevel or 0) == int(meta.permlevel or 0) and r.read for r in rows
                ):
                    notes.append("缺少" + label + "字段读取权限")
        result.append(dict(role=role, title=title, doctype=dt, notes=notes))

    if ADMIN in person.jobs:
        for feature in template(ADMIN)["features"]:
            check(ADMIN, feature["feature"], feature["doctype"], " ".join(feature["required"]))
    doctor = ""
    if PHYSICIAN in person.jobs and (
        not person.practitioner or not medical_staff.doctor_account(person.user)
    ):
        doctor = "未核实到有效医师身份，请检查人员档案"
    for j in (PHYSICIAN, BOOKING):
        check(j, "患者登记", "Patient", "read create", fields=(("patient_name", "姓名"),))
    check(BOOKING, "门诊登记", "Patient Encounter", "read create write")
    check(BOOKING, "安排治疗预约", "Rehab Treatment Task", "read create write")
    check(
        PHYSICIAN,
        "接诊患者",
        "Patient Encounter",
        "read",
        doctor,
        (("status", "接诊状态"), ("encounter_date", "接诊日期")),
    )
    check(PHYSICIAN, "开立康复医嘱", "Rehab Order", "read create write", doctor)
    check(PHYSICIAN, "制定治疗计划", "Therapy Plan", "read create", doctor)
    check(PHYSICIAN, "完成接诊", "Patient Encounter", "read write submit", doctor)
    check(LEAD, "创建排班", "Rehab Staff Roster Plan", "read create write")
    check(LEAD, "治疗分派", "Rehab Team Dispatch Item", "read create write")
    check(
        THERAPIST,
        "执行治疗",
        "Rehab Treatment Task",
        "read",
        ""
        if person.practitioner_status == "Active" and person.kind in ("Therapist", "", None)
        else "核对治疗师身份及资质",
    )
    check(THERAPIST, "提交评估", "Rehab Assessment Task", "read write submit")
    if BILLING in person.jobs:
        allowed = bool(
            frappe.db.exists(
                "User Permission",
                {"allow": "Company", "user": person.user, "apply_to_all_doctypes": 1},
            )
            or frappe.db.exists(
                "User Permission",
                {"allow": "Company", "user": person.user, "applicable_for": "Sales Invoice"},
            )
        )
        check(
            BILLING,
            "已完成治疗来源",
            "Therapy Session",
            "read",
            "" if allowed else "需配置授权收费机构",
        )
        if policy.authority()["supervisor"] and not jobs._restricted():
            for dt, title in (("Sales Invoice", "提交收费单"), ("Payment Entry", "登记收款")):
                matrix[dt] = perms.effective(perms.rows_for(dt))
                check(BILLING, title, dt, "read create write submit")
    return result


@frappe.whitelist(methods=["GET"])
def specials(current=1, keyword="", state="all"):
    _require(people=True)
    if not _grants_allowed():
        A.fail("仅系统权限管理员可核对专项授权。", frappe.PermissionError)
    fields = ["account", "enabled", "function_key", "valid_until", "grant_company"]
    if set(A.fields(GRANT, fields)) != set(fields):
        A.fail("请核对专项授权字段权限。", frappe.PermissionError)
    if state not in ("all", "soon", "active", "expired", "off"):
        A.fail("未知状态。")
    keyword = A.text(keyword, 120, empty=True).casefold()
    start = (A.integer(current, 1, 100000) - 1) * 20
    day = today()
    next_day = str(frappe.utils.add_days(day, 14))
    collector = NamedParameterWrapper()
    staff = directory._queries(
        {**_people_rights(), "can_read_employee": False, "can_read_practitioner": False}, collector
    )[0]
    grants = A.ReadQuery().get_query(
        table=GRANT,
        fields=["name"],
        filters={"function_key": ["in", SPECIAL]},
        order_by=None,
        limit=None,
        ignore_permissions=False,
        db_query_compat=True,
    )
    permitted = grants.get_sql(param_wrapper=collector)
    rows = frappe.db.sql(
        f"""select g.account,g.enabled,g.function_key,g.valid_until,g.grant_company,s.username,s.full_name
      from `tabRehab Individual Authorization` g join ({staff}) s on s.name=g.account
      where g.name in ({permitted}) order by g.enabled desc, g.valid_until is null, g.valid_until,g.name""",
        collector.get_parameters(),
        as_dict=True,
    )
    items = []
    for r in rows:
        r.label = FUNCTIONS[r.function_key]
        r.until = str(r.valid_until or "")
        r.state = (
            "off"
            if not r.enabled
            else "expired"
            if r.until and r.until < day
            else "soon"
            if r.until and r.until <= next_day
            else "active"
        )
        if keyword and not any(
            keyword in (s or "").casefold() for s in (r.username, r.full_name, r.account, r.label)
        ):
            continue
        items.append(r)
    filtered = [i for i in items if state == "all" or state == i.state]
    return A.no_store(
        dict(
            data=filtered[start : start + 20],
            total=len(filtered),
            soon=sum(i.state == "soon" for i in items),
        )
    )
