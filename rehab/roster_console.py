"""Native-permission roster plans and explicit, previewed availability generation."""
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import islice

import frappe
from frappe.utils import getdate, get_datetime, now_datetime
from rehab import charge_access as A, roster_api as R, staff_project_scope as S
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import validate_note
from rehab.roster_permissions import department_scope, require_department, roster_department_scope
from rehab.roster_rules import AVAILABLE, KINDS, expand, normalize_people, normalize_slots, period
from rehab.scheduling_writes import atomic_task_action, controlled_write

CONFIG = ("plan_title", "company", "department", "starts_on", "ends_on", "people_json", "slots_json")
FIELDS = (*CONFIG, "enabled", "revision", "status_reason")
SLOT_FIELDS = ("plan", "plan_title", "plan_revision", "company", "department", "therapist", "work_date", "starts_at", "ends_at", "work_kind", "projects_json", "generated_for", "enabled", "credential_reference", "audit_json")
_projection = ContextVar("rehab_roster_console_projection", default=None)


def access(write=False, doctype=R.PLAN):
    from rehab.console_menu import ROSTER_PLAN, ROSTER_SLOT, require_workstation

    require_workstation(ROSTER_PLAN if doctype == R.PLAN else ROSTER_SLOT)
    A.require(doctype, "read")
    fields = FIELDS if doctype == R.PLAN else SLOT_FIELDS
    if not set(fields).issubset(A.fields(doctype, fields)):
        A.fail("缺少排班字段读取权限。", frappe.PermissionError)
    if write and not set(CONFIG).issubset(A.fields(R.PLAN, CONFIG, "write")):
        A.fail("缺少排班计划字段修改权限。", frappe.PermissionError)


def rights(doc=None):
    writable = set(CONFIG).issubset(A.fields(R.PLAN, CONFIG, "write"))
    readable_slots = A.can(R.SLOT, "read") and set(SLOT_FIELDS).issubset(A.fields(R.SLOT, SLOT_FIELDS))
    return dict(can_create=writable and A.can(R.PLAN, "create"), can_write=writable and A.can(R.PLAN, "write", doc),
                can_view_generated=readable_slots, can_generate=writable and A.can(R.PLAN, "write", doc) and readable_slots and A.can(R.SLOT, "create") and (not doc or bool(doc.enabled) and getdate(doc.ends_on) >= getdate()))


def note(value):
    try:
        return validate_note(value, "变更说明", required=True, maximum=1000)
    except ValueError as error:
        A.fail(str(error))


def normalize(values):
    for key, allowed in (("slots", {"weekday", "start", "end", "kind", "projects"}), ("people", {"therapist", "evidence"})):
        if isinstance(values.get(key), list) and any(isinstance(r, dict) and set(r) - allowed for r in values[key]):
            A.fail("人员或每周班次包含不支持的字段。", frappe.PermissionError)
    try:
        start, end = period(values.get("starts_on"), values.get("ends_on"))
        slots = normalize_slots(values.get("slots"))
        people = normalize_people(values.get("people"), any(r["kind"] in AVAILABLE for r in slots))
    except ValueError as error:
        A.fail(str(error))
    return start, end, slots, people


def validate_plan(doc):
    access(write=True)
    A.require(R.PLAN, "create" if doc.is_new() else "write", doc)
    for dt, field in (("Company", "company"), ("Medical Department", "department")):
        A.checked(dt, doc.get(field))
    old = doc.get_doc_before_save()
    if old and (doc.company, doc.department) != (old.company, old.department):
        A.fail("已有计划的机构和医疗科室不可更改，请复制为新计划。")
    start, end, slots, people = normalize(dict(starts_on=str(doc.starts_on), ends_on=str(doc.ends_on), slots=json.loads(doc.slots_json), people=json.loads(doc.people_json)))
    doc.plan_title = A.text(doc.plan_title)
    if not doc.is_new() and doc.revision != old.revision + 1 and any(doc.get(k) != old.get(k) for k in CONFIG):
        A.fail("计划配置变更须保留新的版本。")


def readable_users(names):
    names = set(names) - {None, ""}
    if department_scope() is not None:
        # These IDs come from checked roster rows, their history or eligible choices.
        return {row.name: row.full_name or "未登记姓名" for row in frappe.get_all(
            "User", filters={"name": ["in", list(names)]}, fields=["name", "full_name"],
        )} if names else {}
    from rehab.team_console import labels
    return labels(names)


def department_staff(company, department, user=None):
    from rehab import medical_staff as M

    require_department(company, department)
    filters = {"department": department, "status": "Active", M.KIND: "Therapist",
               "user_id": user if user else ["is", "set"]}
    rows = frappe.get_all(M.TYPE, filters=filters, fields=["user_id", "employee", M.COMPANY])
    return {row.user_id for row in rows if M._owned_company(row) == company}


def eligible(person, company, department):
    if department_scope() is not None and person not in department_staff(company, department, person):
        return False
    return account_available(person, company, department)


def account_available(person, company, department):
    return S.can_use_account(person, company) and (not department or _visible_link("Medical Department", department, person))


def check_person(person, company, department):
    person = A.text(person)
    if department_scope() is None:
        A.checked("User", person)
    if not eligible(person, company, department):
        A.fail("适用人员须为具有本机构、科室权限的有效康复治疗师。")
    return person


def matches_person(person, label, keyword):
    return keyword in person.casefold() or keyword in label.casefold()


def people_options(company, department, keyword=""):
    keyword = A.text(keyword, 120, empty=True)
    if department_scope() is None:
        from rehab.staff_project_console import visible_users
        people = [(row.name, row.get("full_name") or row.name) for row in visible_users(keyword)]
    else:
        labels = readable_users(department_staff(company, department))
        search = keyword.casefold()
        people = [(person, label) for person, label in labels.items() if matches_person(person, label, search)]
        people.sort(key=lambda row: (row[1], row[0]))
    choices = (dict(value=person, label=label) for person, label in people
               if account_available(person, company, department))
    return list(islice(choices, 50))


def organization_choices():
    from rehab.team_console import options_for

    companies = options_for("Company")
    departments = options_for("Medical Department")
    scope = department_scope()
    if scope is not None:
        companies = [row for row in companies if scope and row["value"] == scope[0]]
        departments = [row for row in departments if scope and row["value"] == scope[1]]
    return dict(companies=companies, departments=departments)


def project_labels(names):
    if not names or not A.can("Therapy Type", "read"):
        return {}
    from rehab.staff_project_console import project_rows, project_label
    return {r.name: project_label(r) for r in project_rows(list(names))}


def present(doc, detail=False, directory_labels=None):
    people, slots = json.loads(doc.people_json), json.loads(doc.slots_json)
    staff_ids = [r["therapist"] for r in people]
    project_ids = sorted({p for r in slots for p in r["projects"]})
    users, projects = (directory_labels if directory_labels is not None
                       else (readable_users(staff_ids), project_labels(project_ids)))
    hidden = any(u not in users for u in staff_ids) or any(p not in projects for p in project_ids)
    result = R.public(doc)
    result.update(**rights(doc), people_count=len(people), slots_count=len(slots), status_reason=doc.status_reason)
    result.update(staff_summary=[users[u] for u in staff_ids if u in users][:3],
                  project_summary=[projects[p] for p in project_ids if p in projects][:3],
                  weekdays=sorted({r["weekday"] for r in slots}), hidden_links=hidden)
    if hidden:
        result.update(can_write=False, can_generate=False)
    if detail:
        result.update(site_today=str(getdate()), site_timezone=frappe.get_system_settings("time_zone"))
        result.update(people=[dict(r, person=users[r["therapist"]]) if r["therapist"] in users
                              else dict(therapist=None, person="无权查看", evidence="") for r in people],
                      slots=[dict(r, projects=[p for p in r["projects"] if p in projects]) for r in slots],
                      staff_choices=[dict(value=k, label=users[k]) for k in staff_ids if k in users],
                      project_choices=[dict(value=k, label=projects[k]) for k in project_ids if k in projects])
    else:
        result["weekly_slots"] = [
            {field: slot[field] for field in ("weekday", "start", "end", "kind")} for slot in slots
        ]
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_options():
    access()
    permissions = rights()
    if department_scope() == ():
        permissions.update(can_create=False, can_write=False, can_generate=False)
    return A.no_store(dict(**permissions, **organization_choices(), work_kinds=KINDS, site_today=str(getdate())))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def search_options(company, kind, keyword="", department=""):
    access()
    A.checked("Company", company)
    scope = department_scope()
    if scope is not None:
        if not department and scope:
            department = scope[1]
        require_department(company, department)
    if department:
        A.checked("Medical Department", department)
    if kind == "project":
        from rehab.staff_project_console import project_rows, project_label
        return A.no_store([dict(value=r.name, label=project_label(r)) for r in project_rows(keyword=keyword, active=True)[:50]])
    if kind == "team":
        A.require("Rehab Therapy Team", "read")
        if "team_name" not in A.fields("Rehab Therapy Team", ["team_name"]):
            A.fail("缺少治疗组名称读取权限。", frappe.PermissionError)
        filters = dict(company=company, enabled=1)
        if department:
            filters["department"] = department
        return A.no_store([dict(value=r.name, label=r.team_name) for r in A.query("Rehab Therapy Team", fields=["name", "team_name"], filters=filters, or_filters={"team_name": ["like", A.like(keyword)]}, limit=50, order_by="team_name")])
    if kind != "person":
        A.fail("选项类型无效。")
    return A.no_store(people_options(company, department, keyword))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def team_people(company, department, team, as_of=None):
    access()
    A.checked("Company", company)
    A.checked("Medical Department", department)
    require_department(company, department)
    from rehab.roster_rules import day
    try:
        today = day(as_of) if as_of else getdate()
    except ValueError as exc:
        A.fail(str(exc))
    if department_scope() is not None:
        from rehab import team_catalog as T

        T.access()
        team_doc = A.checked(T.TEAM, team)
        if not team_doc.enabled or (team_doc.company, team_doc.department) != (company, department):
            A.fail("请选择同一机构和医疗科室下、有权查看的启用治疗组。")
        members = [row.therapist for row in team_doc.members
                   if row.valid_from and getdate(row.valid_from) <= today
                   and (not row.valid_to or getdate(row.valid_to) >= today)
                   and eligible(row.therapist, company, department)]
        labels = readable_users(members)
        return A.no_store([dict(therapist=person, person=labels[person], evidence="")
                           for person in members if person in labels])
    from rehab.team_console import get_team
    doc = get_team(team)
    if doc["hidden_links"] or not doc["enabled"] or (doc["company"], doc["department"]) != (company, department):
        A.fail("请选择同一机构和医疗科室下、有权查看的启用治疗组。")
    today = str(today)
    return A.no_store([dict(therapist=r["therapist"], person=r["person"], evidence="") for r in doc["members"] if r["valid_from"] <= today and (not r["valid_to"] or r["valid_to"] >= today) and S.can_use_account(r["therapist"], company)])


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_plans(company="", department="", therapist="", keyword="", enabled="", week="", current=1, page_size=20):
    access()
    filters = {}
    for dt, field, value in (("Company", "company", company), ("Medical Department", "department", department)):
        if value:
            filters[field] = A.checked(dt, value).name
    if enabled != "" and enabled is not None:
        filters["enabled"] = A.integer(enabled, 0, 1)
    if week:
        from datetime import timedelta
        day = getdate(week); monday = day - timedelta(days=day.weekday())
        filters.update(starts_on=["<=", monday + timedelta(days=6)], ends_on=[">=", monday])
    if therapist:
        therapist = A.text(therapist)
        if department_scope() is None:
            A.checked("User", therapist)
    kwargs = dict(or_filters={"plan_title": ["like", A.like(keyword)]}) if keyword else {}
    rows = A.query(R.PLAN, fields=["name", "people_json"] if therapist else ["name"],
                   filters=filters, order_by="modified desc,name", limit=None, **kwargs)
    if therapist:
        rows = [row for row in rows if any(r["therapist"] == therapist for r in json.loads(row.people_json))]
    size = A.integer(page_size); start = (A.integer(current, 1, 1000000) - 1) * size
    docs = [frappe.get_doc(R.PLAN, r.name) for r in rows[start:start + size]]
    labels = (readable_users({r["therapist"] for doc in docs for r in json.loads(doc.people_json)}),
              project_labels({p for doc in docs for r in json.loads(doc.slots_json) for p in r["projects"]}))
    return A.no_store(dict(data=[present(doc, directory_labels=labels) for doc in docs], total=len(rows), success=True))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_plan(name):
    access()
    return A.no_store(present(A.checked(R.PLAN, name), True))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def save_plan(data):
    access(write=True)
    data = A.payload(data, ("name", "modified", "plan_title", "company", "department", "starts_on", "ends_on", "people", "slots", "reason"))
    reason = note(data.get("reason"))
    start, end, slots, people = normalize(data)
    if data.get("name"):
        doc = A.checked(R.PLAN, data["name"], "write", lock=True)
        A.version(doc, data.get("modified"))
    else:
        A.require(R.PLAN, "create")
        doc = frappe.get_doc(dict(doctype=R.PLAN, enabled=1, revision=0))
    for dt, field in (("Company", "company"), ("Medical Department", "department")):
        doc.set(field, A.checked(dt, data.get(field)).name)
    require_department(doc.company, doc.department)
    if department_scope() is not None:
        from rehab.medical_departments import assert_enabled
        assert_enabled(doc.department)
        for therapist in sorted({row["therapist"] for row in people}):
            S.lock_account(therapist)
    for row in people:
        check_person(row["therapist"], doc.company, doc.department)
    from rehab.project_availability import require_active
    for project in {p for r in slots for p in r["projects"]}:
        A.checked("Therapy Type", project); require_active([project])
    doc.update(dict(plan_title=A.text(data.get("plan_title")), starts_on=start, ends_on=end,
                    people_json=json.dumps(people, ensure_ascii=False, sort_keys=True), slots_json=json.dumps(slots, ensure_ascii=False, sort_keys=True), revision=(doc.revision or 0) + 1))
    with R.writing(R.PLAN):
        doc.save(ignore_permissions=True)
    A.audit(doc, "排班计划维护", reason)
    return A.no_store(dict(name=doc.name, modified=str(doc.modified), revision=doc.revision))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def set_enabled(data):
    access(write=True)
    data = A.payload(data, ("name", "modified", "enabled", "reason"))
    doc = A.checked(R.PLAN, data.get("name"), "write", lock=True)
    A.version(doc, data.get("modified"))
    if "enabled" not in A.fields(R.PLAN, ["enabled"], "write"):
        A.fail("缺少启停字段修改权限。", frappe.PermissionError)
    enabled = A.switch(data.get("enabled")); reason = note(data.get("reason"))
    if bool(doc.enabled) == bool(enabled):
        A.fail("请选择与当前不同的启用状态。")
    if not enabled and doc.get("rehab_roster_controls"):
        controls = json.loads(doc.rehab_roster_controls)
        controls.update(days=0, notice="")
        doc.rehab_roster_controls = json.dumps(controls, ensure_ascii=False)
    doc.enabled, doc.status_reason = enabled, reason
    with R.writing(R.PLAN):
        doc.save(ignore_permissions=True)
    A.audit(doc, "启用排班计划" if enabled else "停用排班计划", reason)
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_generated(name, current=1, page_size=20):
    access(); A.checked(R.PLAN, name); access(doctype=R.SLOT)
    rows = A.query(R.SLOT, fields=["name"], filters={"plan": name}, order_by="work_date desc,starts_at,name", limit=None)
    size = A.integer(page_size); start = (A.integer(current, 1, 1000000) - 1) * size
    docs = [frappe.get_doc(R.SLOT, r.name) for r in rows[start:start + size]]
    users = readable_users([d.therapist for d in docs])
    projects = project_labels({p for d in docs for p in json.loads(d.projects_json)})
    result = []
    for d in docs:
        result.append(dict(name=d.name, person=users.get(d.therapist, "无权查看"), work_date=str(d.work_date), starts_at=str(d.starts_at), ends_at=str(d.ends_at),
                           work_kind=d.work_kind, projects=[projects.get(p, "无权查看") for p in json.loads(d.projects_json)], plan_revision=d.plan_revision, enabled=int(bool(d.enabled))))
    return A.no_store(dict(data=result, total=len(rows), success=True))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_history(name):
    access(); A.checked(R.PLAN, name)
    from html import unescape
    import re
    return A.no_store([dict(name=r.name, creation=r.creation, actor=r.owner, content=unescape(re.sub("<[^>]+>", "", r.content or ""))) for r in frappe.get_all("Comment", filters={"reference_doctype": R.PLAN, "reference_name": name, "comment_type": "Edit"}, fields=["name", "creation", "owner", "content"], order_by="creation desc", limit_page_length=100)])


@contextmanager
def projecting(slot, projects, evidence, *, starts_at=None):
    token = _projection.set(dict(slot=slot.name, company=slot.company, department=slot.department, therapist=slot.therapist,
                                 starts_at=get_datetime(starts_at or slot.starts_at), ends_at=get_datetime(slot.ends_at), projects=set(projects), evidence=evidence, user=frappe.session.user))
    try:
        yield
    finally:
        _projection.reset(token)


def is_projecting(doc):
    context = _projection.get()
    return bool(context and doc.doctype == R.SHIFT and doc.is_new() and doc.enabled and doc.roster_slot == context["slot"]
                and all(doc.get(k) == context[k] for k in ("company", "department", "therapist"))
                and get_datetime(doc.starts_at) == context["starts_at"] and get_datetime(doc.ends_at) == context["ends_at"]
                and doc.therapy_type in context["projects"] and doc.credential_reference == context["evidence"] and frappe.session.user == context["user"])


def generation_doc(data, lock=False):
    access(write=True); access(doctype=R.SLOT)
    doc = A.checked(R.PLAN, data.get("name"), "write", lock=lock)
    if lock and str(doc.modified) != data.get("modified"):
        A.fail("排班计划在预览后已更新，请重新打开计划并预览。", frappe.TimestampMismatchError)
    A.version(doc, data.get("modified")); A.require(R.SLOT, "create")
    if not doc.enabled:
        A.fail("请先启用排班计划。")
    try:
        start, end = period(data.get("starts_on"), data.get("ends_on"))
    except ValueError as error:
        A.fail(str(error))
    if start < getdate() or start < getdate(doc.starts_on) or end > getdate(doc.ends_on) or (end - start).days >= 31:
        A.fail("请选择计划有效期内、从今天起最多 31 天的生成范围。")
    scope = {r["therapist"]: r["evidence"] for r in json.loads(doc.people_json)}
    users = data.get("therapists")
    if not isinstance(users, list) or not 1 <= len(users) <= 100 or any(not isinstance(u, str) or u not in scope for u in users) or len(set(users)) != len(users):
        A.fail("请选择计划范围内、不重复的适用人员。")
    for user in sorted(users):
        if lock:
            S.lock_account(user)
        if department_scope() is None:
            A.checked("User", user)
    return doc, start, end, sorted(users), scope


@contextmanager
def issue_context(target, instruction, project=None):
    """Keep native permission/validation exceptions intact for all roster callers."""
    try:
        yield
    except (frappe.ValidationError, frappe.PermissionError) as error:
        error.roster_issue = dict(target=target, instruction=instruction)
        error.roster_project = project
        raise


def occupied(doctype, record, message, target, instruction):
    error = frappe.ValidationError(message)
    detail = dict(target=target, instruction=instruction)
    # Raw occupancy applies across institutions. Only disclose another roster's
    # interval when both its fields and the specific record are readable.
    times = ["starts_at", "ends_at"]
    if (doctype in (R.SLOT, R.SHIFT) and A.can(doctype, "read")
            and set(times).issubset(A.fields(doctype, times))
            and A.query(doctype, fields=["name"], filters={"name": record.name}, limit=1)
            and A.can(doctype, "read", frappe.get_doc(doctype, record.name))):
        detail.update(starts_at=str(record.starts_at), ends_at=str(record.ends_at))
    error.roster_issue = detail
    raise error


def check_projects(doc, user, start, end, projects, lock=False):
    if not eligible(user, doc.company, doc.department):
        with issue_context("people", "在适用人员中更换治疗师，或请管理员核对其机构和科室授权。"):
            A.fail("人员账号、机构或医疗科室授权已变化。")
    from rehab.admin_qualification import assert_current
    from rehab.project_availability import require_active
    for project in projects:
        with issue_context("schedule", "在每周班次中重新选择可用的治疗项目。", project):
            from rehab.treatment_execution_role import matches, project_role
            therapy = A.checked("Therapy Type", project, lock=lock)
            require_active([project], lock=lock)
            if therapy.get("rehab_departments") and not any(
                r.department == doc.department and (not r.company or r.company == doc.company)
                for r in therapy.rehab_departments
            ):
                A.fail("治疗项目未配置为在本机构、医疗科室执行。")
            if not matches(user, project_role(project, lock)) or not _visible_link("Therapy Type", project, user):
                A.fail("人员执行岗位或项目可见范围与排班不符。")
        with issue_context("qualifications", "核对该人员的项目对照、带教范围和资质有效期，或调整适用人员。", project):
            assert_current(user, doc.company, doc.department, project, start, end, lock=lock)


def check_candidate(doc, user, start, end, row, lock=False, exclude_slots=()):
    check_projects(doc, user, start, end, row["projects"], lock)
    suffix = " for update nowait" if lock else ""
    for dt, condition, message, target, instruction in (
        (R.SLOT, "therapist=%s and COALESCE(enabled,1)=1", "与该人员已启用的排班明细重叠。", "roster_details", "在排班明细中核对已有班次，或调整计划的每周时段。"),
        (R.SHIFT, "therapist=%s and enabled=1", "与该人员已核验的项目班次重叠。", "schedule", "核对已有项目班次，在每周班次中选择其他时段。"),
        ("Rehab Treatment Task", "assigned_to=%s and status in ('Scheduled','Accepted')", "该人员在此时段已有未关闭的治疗任务。", "tasks", "核对治疗任务后调整本次排班时间。"),
    ):
        args = [user]
        if exclude_slots and dt in (R.SLOT, R.SHIFT):
            condition += " and " + ("name" if dt == R.SLOT else "COALESCE(roster_slot,'')") + " not in %s"
            args.append(tuple(exclude_slots))
        overlap = frappe.db.sql(f"select name,starts_at,ends_at from `tab{dt}` where {condition} and starts_at<%s and ends_at>%s order by starts_at,name limit 1" + suffix, (*args, end, start), as_dict=True)
        if overlap:
            occupied(dt, overlap[0], message, target, instruction)
    if frappe.db.sql("select t.name from `tabRehab Treatment Task` t join `tabRehab Task Collaborator` c on c.parent=t.name and c.parenttype='Rehab Treatment Task' where c.therapist=%s and t.status in ('Scheduled','Accepted') and t.starts_at<%s and t.ends_at>%s limit 1" + suffix, (user, end, start)):
        with issue_context("tasks", "核对该人员参与的协作治疗任务，或调整每周班次的时间。"):
            A.fail("与该人员参与的未关闭协作治疗任务冲突。")
    from rehab.native_calendar import appointments, therapy_sessions
    with issue_context("bookings", "核对原生就诊预约，或调整每周班次的时间。"):
        if appointments([], [user], start, end, lock, 1):
            A.fail("该人员在此时段已有原生就诊预约。")
    with issue_context("tasks", "核对原生治疗记录中的人员和实际时段，或调整每周班次的时间。"):
        if therapy_sessions([], [user], start, end, lock, 1):
            A.fail("该人员在此时段已有原生治疗记录。")
    if row["kind"] in AVAILABLE:
        from rehab.roster_absence import assert_available
        with issue_context("absences", "核对人事请假、调休或出差记录，调整人员或时段后重新预览。"):
            assert_available(doc.company, user, start, end, lock)


def compile_generation(data, lock=False):
    doc, start, end, users, evidence = generation_doc(data, lock)
    # Existing days belong to their original version, including ended or swapped rows.
    previous = frappe.db.sql("select name,COALESCE(NULLIF(generated_for,''),therapist) as original_staff,work_date,plan_revision from `tabRehab Staff Roster Slot` where plan=%s and COALESCE(NULLIF(generated_for,''),therapist) in %s and work_date between %s and %s order by name" + (" for update nowait" if lock else ""), (doc.name, tuple(users), start, end), as_dict=True)
    days = {(r.original_staff, getdate(r.work_date)) for r in previous}
    visible = {r.name for r in A.query(R.SLOT, fields=["name"], filters={"plan": doc.name}, limit=None)}
    candidates = [(u, day, left, right, row) for u in users for day, left, right, row in expand(json.loads(doc.slots_json), start, end)]
    if len(candidates) > 300 or sum(len(row["projects"]) for _, _, _, _, row in candidates) > 1000:
        A.fail("每次最多预览 300 条明细及 1000 条可用项目班次，请缩小范围。")
    names = readable_users(users)
    project_names = project_labels({p for _, _, _, _, row in candidates for p in row["projects"]})
    result, ready = [], []
    for user, day, left, right, row in candidates:
        status, issue, detail = "Ready", "", None
        versions = sorted({r.plan_revision for r in previous if r.original_staff == user and getdate(r.work_date) == day and r.name in visible})
        if (user, day) in days:
            status, issue = "Existing", "该计划在此人员、日期已有明细，保留原记录；不会覆盖或补写。"
        elif left <= now_datetime():
            status, issue = "Past", "该时段已经开始，跳过生成。"
        else:
            messages = list(frappe.local.message_log or [])
            try:
                check_candidate(doc, user, left, right, row, lock)
            except (frappe.ValidationError, frappe.PermissionError) as error:
                status, issue = "Blocked", str(error)
                detail = getattr(error, "roster_issue", None)
                project = project_names.get(getattr(error, "roster_project", None))
                if detail and project:
                    detail["project"] = project
            finally:
                frappe.local.message_log = messages
        if status == "Ready":
            ready.append((user, day, left, right, row))
        result.append(dict(key=f"{user}:{left}", therapist=user, person=names.get(user, user), work_date=str(day), starts_at=str(left), ends_at=str(right), work_kind=row["kind"],
                           projects=[project_names.get(p, "无权查看") for p in row["projects"]], status=status, issue=issue, issue_detail=detail, previous_revisions=versions))
    counts = {key: sum(r["status"] == key for r in result) for key in ("Ready", "Existing", "Past", "Blocked")}
    return doc, result, counts, ready, evidence


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def preview_generation(data):
    data = A.payload(data, ("name", "modified", "starts_on", "ends_on", "therapists", "reason"))
    data["reason"] = note(data.get("reason"))
    doc, rows, counts, _, _ = compile_generation(data)
    token = frappe.generate_hash(length=40)
    frappe.cache.set_value("rehab_roster_preview:" + token, dict(user=frappe.session.user, sid=frappe.session.sid, intent=data, digest=digest(rows)), expires_in_sec=300)
    return A.no_store(dict(token=token, rows=rows, counts=counts, revision=doc.revision, can_confirm=bool(counts["Ready"] and not counts["Blocked"])))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def confirm_generation(data):
    from rehab.operations_v13_store import run_once

    data = A.payload(data, ("token",))
    token = A.text(data.get("token"), 40)
    access(write=True)
    access(doctype=R.SLOT)
    A.require(R.SLOT, "create")
    # A committed receipt and the generated shifts share one transaction. Its
    # key includes the session, so another login cannot replay a preview token.
    key = digest(["roster_generation", frappe.session.user, frappe.session.sid, token])
    result = run_once("roster_generation", key, {"preview": key},
                      lambda: generate_previewed_slots(token),
                      lambda receipt: A.checked(R.PLAN, receipt["plan"], "write"))
    return A.no_store(result)


def generate_previewed_slots(token):
    cached = frappe.cache.get_value("rehab_roster_preview:" + token)
    if not cached or (cached["user"], cached["sid"]) != (frappe.session.user, frappe.session.sid):
        A.fail("预览已失效，请重新预览后生成。", frappe.PermissionError)
    doc, rows, counts, ready, evidence = compile_generation(cached["intent"], lock=True)
    if digest(rows) != cached["digest"] or counts["Blocked"]:
        A.fail("排班条件已变化，请重新预览并核对冲突。")
    if not ready:
        A.fail("没有需要生成的新明细。")
    reason = cached["intent"]["reason"]
    return write_ready(doc,ready,evidence,reason,counts["Existing"]+counts["Past"])


def write_ready(doc, ready, evidence, reason, skipped=0, action="Generate"):
    for user, day, start, end, row in ready:
        # Reuse the existing slot and shift controllers, with an exact derived-row scope.
        slot = frappe.get_doc(dict(doctype=R.SLOT, plan=doc.name, plan_title=doc.plan_title, plan_revision=doc.revision, company=doc.company, department=doc.department,
                                   therapist=user, work_date=day, starts_at=start, ends_at=end, work_kind=row["kind"], projects_json=json.dumps(row["projects"]), generated_for=user,
                                   credential_reference=evidence[user], enabled=1, audit_json=json.dumps(dict(action=action, reason=reason, sequence=1), ensure_ascii=False)))
        A.require(R.SLOT, "create", slot)
        with R.writing(R.SLOT):
            slot.insert(ignore_permissions=True)
        with projecting(slot, row["projects"], evidence[user]):
            R.project_slot(slot, row["projects"], evidence[user])
    A.audit(doc, "生成排班明细", f"计划版本 {doc.revision}，生成 {len(ready)} 条，跳过 {skipped} 条；{reason}")
    return dict(created=len(ready), shifts=sum(len(r["projects"]) for _, _, _, _, r in ready), skipped=skipped, revision=doc.revision, plan=doc.name)
