"""Personnel overview built from the exact rows and grants of the three source directories."""

from collections import Counter, defaultdict
from datetime import date
import json
import frappe
from frappe.query_builder.terms import NamedParameterWrapper
from frappe.utils import now_datetime, today
from rehab import (
    charge_access as A,
    personnel_directory as D,
    medical_staff as M,
    department_directory as departments,
)
from rehab.console.console_role_permissions import digest
from rehab.role_catalog import JOBS, LEAD, THERAPIST, PHYSICIAN

PROFILE = "Rehab Personnel Profile"
CREDENTIAL = "Rehab Personnel Credential"
CHANGE = "Rehab Personnel Change"
INDEX = {"user": "account_key", "employee": "employee_key", "practitioner": "medical_key"}
TITLES = {
    "phone": "联系电话",
    "photo": "人员照片",
    "employment": "用工类型",
    "title": "专业技术职称",
}


def enabled():
    return (departments.admin() or "System Manager" in A.roles()) and frappe.db.table_exists(CHANGE)


def require():
    D.require_staff()
    if not enabled():
        A.fail("无权查看人员管理资料。", frappe.PermissionError)


def index(row):
    return {f: digest([k, row[k]]) for k, f in INDEX.items() if row.get(k)}


def record(row, action, reason, summary):
    if any(row.get(k) for k in INDEX) and frappe.db.table_exists(CHANGE):
        frappe.get_doc(
            dict(
                doctype=CHANGE,
                name=frappe.generate_hash(length=24),
                **index(row),
                action_label=action,
                reason=reason,
                summary=summary,
            )
        ).db_insert()


def profile_names(row):
    keys = index(row)
    return [keys[k] for k in ("employee_key", "medical_key") if k in keys]


def stored(dt, keys, lock=False):
    for key in keys:
        data = frappe.db.get_value(dt, {"subject_key": key}, "payload_json", for_update=lock)
        if data:
            return json.loads(data)
    return [] if dt == CREDENTIAL else {}


def write(dt, key, payload):
    encoded = json.dumps(payload, ensure_ascii=False)
    if frappe.db.get_value(dt, key, "name", for_update=True):
        frappe.db.set_value(dt, key, "payload_json", encoded)
    else:
        frappe.get_doc(
            dict(doctype=dt, name=key, subject_key=key, payload_json=encoded)
        ).db_insert()


def source(rights, key=""):
    params = NamedParameterWrapper()
    sql = D._directory_sql(*D._queries(rights, params))
    args = params.get_parameters()
    if key:
        args["identity"] = A.text(key, 200)
    rows = frappe.db.sql(
        sql
        + "SELECT * FROM people"
        + (" WHERE `key`=%(identity)s" if key else "")
        + " ORDER BY display_name,`key`",
        args,
        as_dict=True,
    )
    for row in rows:
        for prop in ("employee_name", "practitioner_name", "full_name"):
            row.pop(prop, None)
    return rows


def resolve(key):
    require()
    if not key:
        A.fail("请选择人员档案。")
    rows = source(D._read_rights(), key)
    if len(rows) != 1:
        A.fail("人员关联已变化或超出可见范围，请重新选择。", frappe.PermissionError)
    return rows[0]


def docs(row, lock=False):
    u = A.checked("User", row.user, lock=lock) if row.user else None
    e = D.hr._checked(row.employee, lock=lock) if row.employee else None
    p = M._directory_doc(row.practitioner, lock=lock) if row.practitioner else None
    if (
        e
        and p
        and (
            p.employee
            and p.employee != e.name
            or p.get(M.COMPANY)
            and p.get(M.COMPANY) != e.company
        )
    ):
        A.fail("员工和医务档案的机构或关联不一致，请核实。")
    for doc in (e, p):
        if doc and doc.user_id and row.user and doc.user_id != row.user:
            A.fail("人员登录关联已变化。")
    return u, e, p


def state(row, lock=False):
    u, e, p = docs(row, lock)
    profile = stored(PROFILE, profile_names(row), lock)
    credentials = stored(CREDENTIAL, [index(row)["medical_key"]], lock) if p else []
    version = digest(
        [
            row.key,
            *[(doc.name, doc.modified) if doc else None for doc in (u, e, p)],
            profile,
            credentials,
        ]
    )
    return frappe._dict(
        user=u, employee=e, medical=p, profile=profile, credentials=credentials, version=version
    )


def visible_work(rows):
    users = {r.user for r in rows if r.user}
    companies = {r.company for r in rows if r.company}
    found = {}
    if not users or not companies:
        return found
    for dt, field, where, label in (
        ("Rehab Staff Project Scope", "therapist", {}, "项目对照"),
        (
            "Rehab Staff Roster Slot",
            "therapist",
            dict(enabled=1, ends_at=[">=", now_datetime()]),
            "未结束班次",
        ),
        (
            "Rehab Treatment Task",
            "assigned_to",
            dict(status=["in", ["Scheduled", "Accepted"]]),
            "待办治疗",
        ),
        (
            "Rehab Assessment Task",
            "assigned_to",
            dict(status=["in", ["Assigned", "In Progress"]]),
            "待办评估",
        ),
    ):
        if not departments.readable(dt, {field, "company", *where}):
            continue
        filters = {**where, field: ["in", list(users)], "company": ["in", list(companies)]}
        found[label] = Counter(
            {
                (r.company, r.get(field)): int(r.total)
                for r in A.query(
                    dt,
                    fields=["company", field, {"COUNT": "name", "as": "total"}],
                    filters=filters,
                    group_by="company, " + field,
                    limit=None,
                    order_by=None,
                )
            }
        )
    dt = "Rehab Therapy Team"
    if departments.readable(dt, {"company", "members", "enabled", "department"}):
        child = frappe.get_meta(dt).get_field("members").options
        read = {"therapist", "valid_from", "valid_to"}
        if read.issubset(A.fields(child, list(read), parent=dt)):
            teams = {
                r.name: r.company
                for r in A.query(
                    dt,
                    fields=["name", "company"],
                    filters={"company": ["in", list(companies)], "enabled": 1},
                    limit=None,
                    order_by=None,
                )
            }
            found["有效治疗组"] = Counter()
            if teams:
                members = frappe.get_all(
                    child,
                    filters={
                        "parenttype": dt,
                        "parent": ["in", list(teams)],
                        "therapist": ["in", list(users)],
                        "valid_from": ["<=", today()],
                    },
                    or_filters=[["valid_to", "is", "not set"], ["valid_to", ">=", today()]],
                    fields=["parent", "therapist"],
                )
                found["有效治疗组"].update((teams[r.parent], r.therapist) for r in members)
    return found


def enrich(rows, rights, population=None):
    users = {r.user for r in rows if r.user}
    jobs = defaultdict(list)
    allowed = rights["can_read_user"] and D.role_access()["can_view"]
    if users and allowed:
        for rec in frappe.get_all(
            "Has Role",
            filters={
                "parenttype": "User",
                "parent": ["in", list(users)],
                "role": ["in", list(JOBS)],
            },
            fields=["parent", "role"],
        ):
            jobs[rec.parent].append(rec.role)
    clinical = {index(r)["medical_key"] for r in rows if r.practitioner}
    certs = (
        {
            r.subject_key: json.loads(r.payload_json)
            for r in frappe.get_all(
                CREDENTIAL,
                filters={"subject_key": ["in", list(clinical)]},
                fields=["subject_key", "payload_json"],
            )
        }
        if clinical
        else {}
    )
    work = visible_work(rows)
    population = rows if population is None else population
    counts = {
        k: Counter(r.get(k) for r in population if r.get(k))
        for k in ("employee", "user", "employee_number")
    }
    counts["employee_number"] = Counter(
        (r.company, r.employee_number) for r in population if r.employee_number
    )
    managed = None
    if allowed and any(LEAD in j for j in jobs.values()) and D.hr.can("Department"):
        managed = {
            n.get("profile", {}).get("manager")
            for n in departments.directory()["nodes"]
            if not n.get("disabled")
        }
    for row in rows:
        problems = []
        notes = []
        current = jobs[row.user]
        row["jobs"] = sorted(current) if allowed else None
        if (
            row.employee_status == "Active"
            and not row.department
            and "department" in D.hr.fields(["department"])
        ):
            problems.append("未分配组织部门")
        if row.employee_status in ("Left", "Suspended", "Inactive"):
            if row.user_enabled:
                problems.append("非在职人员账号仍启用")
            if row.practitioner_status == "Active":
                problems.append("医务档案仍启用")
        if counts["user"][row.user] > 1 or counts["employee"][row.employee] > 1:
            problems.append("账号或员工存在多条关联")
        if (
            row.employee_number
            and counts["employee_number"][(row.company, row.employee_number)] > 1
        ):
            problems.append("机构内工号重复")
        if row.user and allowed and row.user_type == "System User" and not current:
            problems.append("未分配康复岗位")
        if row.practitioner_status == "Active":
            if rights["can_read_user"] and not row.user:
                notes.append("未见关联工作台账号")
            if not row.medical_department:
                problems.append("缺少医疗科室")
            if row.user and not row.user_enabled:
                problems.append("工作台账号未启用")
        if rights["can_read_practitioner"]:
            for job, kind in ((PHYSICIAN, "Doctor"), (THERAPIST, "Therapist"), (LEAD, None)):
                if job in current and (
                    row.practitioner_status != "Active" or (kind and row.kind and row.kind != kind)
                ):
                    problems.append(JOBS[job] + "身份待核对")
        if (
            LEAD in current
            and managed is not None
            and (not row.employee or row.employee not in managed)
        ):
            notes.append("未见部门负责人任命")
        if row.practitioner:
            credentials = certs.get(index(row)["medical_key"], [])
            for c in credentials:
                if not c.get("until"):
                    continue
                days = (date.fromisoformat(c["until"]) - date.fromisoformat(today())).days
                if days < 0:
                    problems.append("资质已到期")
                elif days <= 30:
                    notes.append("资质将在 30 天内到期")
        row["work"] = (
            {k: v[(row.company, row.user)] for k, v in work.items()}
            if row.user and row.company
            else {}
        )
        if THERAPIST in current and row.practitioner_status == "Active":
            for key, tip in (
                ("项目对照", "未见项目对照，核对项目适用规则"),
                ("有效治疗组", "未见有效治疗组"),
                ("未结束班次", "暂无当前或未来班次"),
            ):
                if row.work.get(key) == 0:
                    notes.append(tip)
        row["issues"] = list(dict.fromkeys(problems))
        row["notes"] = list(dict.fromkeys(notes))


@frappe.whitelist(methods=["GET"])
def listing(keyword="", company="", department="", job="", view="all", current=1, page_size=20):
    require()
    rights = D._rights()
    rows = source(rights)
    scope = [
        x
        for x in rows
        if (not company or x.company == company)
        and (
            not department
            or (not x.department if department == "__none__" else x.department == department)
        )
    ]
    tree = []
    if D.hr.can("Department"):
        tree = [
            dict(
                name=n.name,
                title=n.get("department_name") or n.name,
                parent=n.get("parent_department"),
                company=n.get("company"),
            )
            for n in departments._nodes()
            if n.get("company") and not n.get("disabled")
        ]
    companies = sorted({n["company"] for n in tree} | {x.company for x in rows if x.company})
    enrich(scope, rights, rows)

    def match(x, v):
        return {
            "all": True,
            "user": bool(x.user_enabled),
            "employee": x.employee_status == "Active",
            "practitioner": x.practitioner_status == "Active",
            "issues": bool(x.issues),
            "notes": bool(x.notes),
            "former": x.employee_status in ("Left", "Suspended", "Inactive"),
        }.get(v, False)

    totals = {
        v: sum(match(r, v) for r in scope)
        for v in ("all", "employee", "practitioner", "user", "issues", "notes", "former")
    }
    term = A.text(keyword, 120, empty=True).casefold()
    results = [
        r
        for r in scope
        if match(r, view)
        and (not job or job in (r.jobs or []))
        and (
            not term
            or any(
                term in (r.get(f) or "").casefold()
                for f in (
                    "display_name",
                    "employee_number",
                    "employee",
                    "user",
                    "username",
                    "practitioner",
                )
            )
        )
    ]
    size = A.integer(page_size, 1, 100)
    off = (A.integer(current, 1, 100000) - 1) * size
    return A.no_store(
        dict(
            data=results[off : off + size],
            total=len(results),
            success=True,
            totals=totals,
            companies=companies,
            departments=tree,
            jobs=JOBS if rights["can_read_user"] and D.role_access()["can_view"] else {},
            rights=rights,
        )
    )


@frappe.whitelist(methods=["GET"])
def detail(key):
    row = resolve(key)
    snapshot = state(row)
    rights = D._rights()
    enrich([row], rights, source(rights))
    employee = D.hr.detail(row.employee) if row.employee else None
    medical = M.detail(row.practitioner) if row.practitioner else None
    return A.no_store(
        dict(
            row=row,
            version=snapshot.version,
            profile=snapshot.profile,
            credentials=snapshot.credentials,
            employee=employee,
            medical=medical,
            can_profile=bool(
                (employee and employee["can_edit"])
                or (not employee and medical and medical.get("can_edit"))
            ),
            can_credential=bool(medical and medical.get("can_edit")),
            can_move=bool(employee and employee["can_edit"]),
            can_status=bool(employee and employee["can_status"]),
        )
    )


@frappe.whitelist(methods=["GET"])
def history(key, current=1):
    row = resolve(key)
    filters = index(row)
    page = A.integer(current, 1, 100000)
    records = frappe.get_all(
        CHANGE,
        or_filters=filters,
        fields=["name", "creation", "owner", "action_label", "reason", "summary"],
        limit_start=(page - 1) * 20,
        limit_page_length=21,
        order_by="creation desc,name desc",
    )
    return A.no_store(dict(data=records[:20], more=len(records) > 20))
