"""Scoped weekly templates and real availability projections."""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

import frappe
from frappe.utils import cint, getdate

from rehab import staff_project_api, staff_project_scope
from rehab.admin_policy import canonical, identifier
from rehab.assessment_api import _query_for, _visible_link
from rehab.assessment_rules import validate_note
from rehab.care_catalog import check_version, rule
from rehab.care_masters import RetainedDocument
from rehab.care_rules import parse_object
from rehab.permissions import is_manager
from rehab.roster_rules import AVAILABLE, KINDS, day, expand, normalize_people, normalize_slots, period
from rehab.scheduling_writes import atomic_task_action, controlled_write

PLAN = "Rehab Staff Roster Plan"
SLOT = "Rehab Staff Roster Slot"
SHIFT = "Rehab Staff Shift"
ROUTE = "/12/15"
DETAIL_ROUTE = "/12/16"
_writing = ContextVar("rehab_roster_write", default=None)
HEADERS = ("name", "plan_title", "company", "department", "starts_on", "ends_on", "enabled", "revision", "modified")


def deny():
    frappe.throw("当前岗位、机构或科室不允许办理排班计划。", frappe.PermissionError)


def access(company=None, department=None, route=ROUTE):
    if not is_manager():
        deny()
    from rehab.admin_role_api import restricted_menu_paths

    paths = restricted_menu_paths()
    if paths is not None and route not in paths:
        deny()
    if company and not _visible_link("Company", company) or department and not _visible_link("Medical Department", department):
        deny()


@contextmanager
def writing(kind):
    token = _writing.set(kind)
    try:
        yield
    finally:
        _writing.reset(token)


class RosterPlan(RetainedDocument):
    def validate(self):
        if _writing.get() != PLAN or self.docstatus:
            deny()


class RosterSlot(RetainedDocument):
    def validate(self):
        if _writing.get() != SLOT or self.docstatus:
            deny()
        previous = self.get_doc_before_save()
        if previous:
            fixed = ("plan", "plan_title", "plan_revision", "company", "department", "work_date",
                     "work_kind", "projects_json")
            if any(self.get(key) != previous.get(key) for key in fixed):
                deny()
            if self.generated_for != (previous.generated_for or previous.therapist):
                deny()

    def on_doctype_update(self):
        frappe.db.add_index(SLOT, ["plan", "therapist", "work_date"], "rehab_roster_day")
        frappe.db.add_index(SLOT, ["therapist", "starts_at", "ends_at"], "rehab_roster_person")
        frappe.db.add_index(SLOT, ["work_date", "company"], "rehab_roster_date")


def guard_native_shift(doc, old):
    """A projected row is managed as a single roster slot; absence cannot be overridden by a manual row."""
    slot = doc.get("roster_slot")
    if (slot or old and old.get("roster_slot")) and _writing.get() != SHIFT:
        frappe.throw("该资质班次来自排班明细，请通过排班业务维护。", frappe.PermissionError)
    if not doc.enabled or not frappe.db.exists("DocType", SLOT):
        return
    if frappe.db.sql(
        f"""SELECT name FROM `tab{SLOT}` WHERE therapist=%s AND name!=%s AND COALESCE(enabled,1)=1
            AND starts_at < %s AND ends_at > %s LIMIT 1 FOR UPDATE""",
        (doc.therapist, slot or "", doc.ends_at, doc.starts_at),
    ):
        frappe.throw("该治疗师在此时段已有排班明细，请通过排班业务核对。")


def retiring_projection(doc, old):
    if _writing.get() != SHIFT or not old or not old.get("roster_slot") or doc.enabled:
        return False
    return all(doc.get(field) == old.get(field) for field in (
        "roster_slot", "therapist", "company", "department", "therapy_type", "starts_at",
        "ends_at", "credential_reference", "verified_by",
    ))


def read(name, lock=False):
    access()
    doc = frappe.get_doc(PLAN, rule(identifier, name, "排班计划"), for_update=lock)
    access(doc.company, doc.department)
    return doc


def person_choice(name):
    return staff_project_api.label("User", name, "full_name")


def project_choice(name):
    if not _visible_link("Therapy Type", name):
        deny()
    return staff_project_api.label("Therapy Type", name, "therapy_type")


def public(doc):
    return {key: str(doc.get(key)) if key in ("starts_on", "ends_on", "modified") else doc.get(key)
            for key in HEADERS}


def plan_detail(doc):
    people = json.loads(doc.people_json)
    slots = json.loads(doc.slots_json)
    project_names = sorted({project for slot in slots for project in slot["projects"]})
    return dict(public(doc), people=people, slots=slots,
                staff_choices=[person_choice(row["therapist"]) for row in people],
                project_choices=[project_choice(name) for name in project_names])


def organization_options(route):
    access(route=route)
    return dict(
        companies=frappe.get_list("Company", fields=["name as value", "name as label"], order_by="name", limit_page_length=0),
        departments=frappe.get_list("Medical Department", fields=["name as value", "name as label"], order_by="name", limit_page_length=0),
    )


@frappe.whitelist(methods=["GET"])
def options():
    return organization_options(ROUTE)


@frappe.whitelist(methods=["GET"])
def choices(company, kind, search=""):
    access(company)
    return staff_project_api.choices(company, kind, search, active_only=1)


@frappe.whitelist(methods=["GET"])
def directory(company="", department="", therapist="", week="", search="", enabled=None, page=1, page_size=20):
    access(company, department)
    where = [f"p.{field} IN (" + _query_for(dt, frappe.session.user).replace("%", "%%") + ")"
             for dt, field in (("Company", "company"), ("Medical Department", "department"))]
    args = []
    for key, value in (("company", company), ("department", department)):
        if value:
            where.append(f"p.{key}=%s")
            args.append(value)
    if therapist:
        if not company or not staff_project_scope.can_use_account(rule(identifier, therapist, "治疗师"), company):
            deny()
        where.append("JSON_CONTAINS(p.people_json, JSON_OBJECT('therapist', %s))=1")
        args.append(therapist)
    if week:
        anchor = rule(day, week)
        monday = anchor - timedelta(days=anchor.weekday())
        where.append("p.starts_on<=%s AND p.ends_on>=%s")
        args.extend((monday + timedelta(days=6), monday))
    if search:
        where.append("p.plan_title LIKE %s")
        args.append(staff_project_api.search_pattern(search))
    if enabled not in (None, ""):
        if str(enabled) not in ("0", "1"):
            frappe.throw("启用状态无效。")
        where.append("p.enabled=%s")
        args.append(cint(enabled))
    query = f"FROM `tab{PLAN}` p WHERE " + " AND ".join(where)
    size = max(1, min(cint(page_size) or 20, 100))
    offset = (max(1, cint(page)) - 1) * size
    rows = frappe.db.sql("SELECT p.* " + query + " ORDER BY p.modified DESC,p.name LIMIT %s OFFSET %s",
                         (*args, size, offset), as_dict=True)
    return dict(rows=[dict(public(row), people_count=len(json.loads(row.people_json)),
                           slots_count=len(json.loads(row.slots_json))) for row in rows],
                total=frappe.db.sql("SELECT COUNT(*) " + query, args)[0][0])


@frappe.whitelist(methods=["GET"])
def detail(name):
    return plan_detail(read(name))


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def save(values, name=None, expected=None):
    access()
    values = rule(parse_object, values, "排班计划")
    company, department = (rule(identifier, values.get(key), label)
                           for key, label in (("company", "机构"), ("department", "科室")))
    access(company, department)
    title = rule(validate_note, values.get("plan_title"), "模板名称", required=True, maximum=140)
    start, end = rule(period, values.get("starts_on"), values.get("ends_on"))
    slots = rule(normalize_slots, values.get("slots"))
    people = rule(normalize_people, values.get("people"), any(row["kind"] in AVAILABLE for row in slots))
    if any(not staff_project_scope.can_use_account(row["therapist"], company) for row in people):
        frappe.throw("适用人员须为本机构已启用的康复治疗师。")
    from rehab.staff_project_api import require_project

    for project in {project for slot in slots for project in slot["projects"]}:
        require_project(project, grant=True)
    if name:
        doc = read(name, lock=True)
        check_version(doc, expected)
        if (doc.company, doc.department) != (company, department):
            frappe.throw("已有模板的机构和科室不可更改。")
    else:
        doc = frappe.get_doc(dict(doctype=PLAN, company=company, department=department, enabled=1, revision=0))
    doc.update(dict(plan_title=title, starts_on=start, ends_on=end, people_json=canonical(people),
                    slots_json=canonical(slots), revision=(doc.revision or 0) + 1))
    with writing(PLAN):
        doc.save(ignore_permissions=True)
    return plan_detail(doc)


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def set_enabled(name, expected, enabled, reason):
    doc = read(name, lock=True)
    check_version(doc, expected)
    if str(enabled) not in ("0", "1"):
        frappe.throw("启用状态无效。")
    note = rule(validate_note, reason, "原因", required=True, maximum=400)
    if doc.enabled != cint(enabled):
        doc.update(dict(enabled=cint(enabled), status_reason=note))
        with writing(PLAN):
            doc.save(ignore_permissions=True)
    return public(doc)


def existing_days(plan, therapists, start, end):
    return {(row.original_staff, getdate(row.work_date)) for row in frappe.db.sql(
        f"""SELECT COALESCE(NULLIF(generated_for,''),therapist) AS original_staff,work_date FROM `tab{SLOT}`
            WHERE plan=%s AND COALESCE(NULLIF(generated_for,''),therapist) IN %s
            AND work_date BETWEEN %s AND %s FOR UPDATE""",
        (plan, tuple(therapists), start, end), as_dict=True,
    )}


def assert_open_slot(person, start, end, exclude=()):
    keys = tuple(exclude) or ("__no_roster_slot__",)
    for dt, condition, args in (
        (SLOT, "therapist=%s AND COALESCE(enabled,1)=1 AND name NOT IN %s", (person, keys)),
        (SHIFT, "therapist=%s AND enabled=1 AND COALESCE(roster_slot,'') NOT IN %s", (person, keys)),
        ("Rehab Treatment Task", "assigned_to=%s AND status IN ('Scheduled','Accepted')", (person,)),
    ):
        if frappe.db.sql(f"""SELECT name FROM `tab{dt}` WHERE {condition}
                            AND starts_at<%s AND ends_at>%s LIMIT 1 FOR UPDATE""", (*args, end, start)):
            frappe.throw("所选时段与已有排班、资质班次或未关闭治疗任务重叠，请先核对。")


def insert_slot(doc, therapist, evidence, work_date, start, end, data):
    from rehab.admin_qualification import assert_current

    assert_open_slot(therapist, start, end)
    for project in data["projects"]:
        assert_current(therapist, doc.company, doc.department, project, start, end, lock=True)
    slot = frappe.get_doc(dict(doctype=SLOT, plan=doc.name, plan_revision=doc.revision, plan_title=doc.plan_title,
                              company=doc.company, department=doc.department, therapist=therapist, work_date=work_date,
                              starts_at=start, ends_at=end, work_kind=data["kind"], projects_json=canonical(data["projects"]),
                              generated_for=therapist, credential_reference=evidence, enabled=1))
    with writing(SLOT):
        slot.insert(ignore_permissions=True)
    project_slot(slot, data["projects"], evidence)


def project_slot(slot, projects, evidence):
    with writing(SHIFT):
        for project in projects:
            frappe.get_doc(dict(doctype=SHIFT, therapist=slot.therapist, company=slot.company, department=slot.department,
                                therapy_type=project, starts_at=slot.starts_at, ends_at=slot.ends_at, credential_reference=evidence,
                                roster_slot=slot.name, enabled=1)).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def generate(name, expected, starts_on, ends_on, therapists):
    doc = read(name, lock=True)
    check_version(doc, expected)
    start, end = rule(period, starts_on, ends_on)
    if not doc.enabled:
        frappe.throw("请先启用排班模板。")
    if start < getdate() or start < getdate(doc.starts_on) or end > getdate(doc.ends_on) or (end-start).days >= 31:
        frappe.throw("请选择模板有效期内、从今天起最多 31 天的生成范围。")
    scope = {row["therapist"]: row["evidence"] for row in json.loads(doc.people_json)}
    people = frappe.parse_json(therapists)
    if not isinstance(people, list) or not 1 <= len(people) <= 100 or any(
        not isinstance(person, str) or person not in scope for person in people
    ) or len(set(people)) != len(people):
        frappe.throw("请选择模板范围内的治疗师。")
    for person in sorted(people):
        staff_project_scope.lock_account(person)
        if not staff_project_scope.can_use_account(person, doc.company):
            frappe.throw("治疗师的机构授权或账号状态已变化。")
    previous = existing_days(doc.name, people, start, end)
    schedule = list(expand(json.loads(doc.slots_json), start, end))
    scheduled = [(person, current, left, right, row) for person in sorted(people)
                 for current, left, right, row in schedule if (person, current) not in previous]
    if len(scheduled) > 300 or sum(len(row["projects"]) for _, _, _, _, row in scheduled) > 1000:
        frappe.throw("每次最多生成 300 条明细及 1000 条资质班次，请缩小日期或人员范围。")
    from rehab.staff_project_api import require_project

    for project in {project for _, _, _, _, row in scheduled for project in row["projects"]}:
        require_project(project, grant=True)
    for person, current, left, right, row in scheduled:
        insert_slot(doc, person, scope[person], current, left, right, row)
    return dict(created=len(scheduled), skipped_days=len(previous), plan=doc.name, revision=doc.revision)


@frappe.whitelist(methods=["GET"])
def history(name, page=1, page_size=10):
    doc = read(name)
    size = max(1, min(cint(page_size) or 10, 100))
    offset = (max(1, cint(page)) - 1) * size
    rows = frappe.get_all(SLOT, filters={"plan": doc.name}, order_by="work_date desc, starts_at, therapist",
                          fields=["name", "therapist", "work_date", "starts_at", "ends_at", "work_kind",
                                  "projects_json", "plan_revision"], start=offset, page_length=size)
    people = {person: person_choice(person)["label"] for person in {row.therapist for row in rows}}
    projects = {}
    for row in rows:
        keys = json.loads(row.pop("projects_json"))
        for project in keys:
            if project not in projects:
                projects[project] = project_choice(project)["label"]
        row.update(person=people[row.therapist], work_label=KINDS[row.work_kind],
                   projects=[projects[project] for project in keys])
    return dict(rows=rows, total=frappe.db.count(SLOT, {"plan": doc.name}))
