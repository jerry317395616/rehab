"""Scoped weekly templates and real availability projections."""
from rehab.function_access import business_whitelist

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
    from rehab.roster_console import access as native_access
    native_access(doctype=SLOT if route == DETAIL_ROUTE else PLAN)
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
        from rehab.roster_console import validate_plan
        validate_plan(self)


class RosterSlot(RetainedDocument):
    def validate(self):
        if _writing.get() != SLOT or self.docstatus:
            frappe.throw("排班明细须通过生成或预览确认操作维护。", frappe.PermissionError)
        from rehab.charge_access import require
        require(SLOT, "create" if self.is_new() else "write", self)
        previous = self.get_doc_before_save()
        if previous:
            from rehab.roster_change_guard import allows_projects, allows_slot
            if not allows_slot(self):
                frappe.throw("请通过排班明细的预览确认操作修改班次。", frappe.PermissionError)
            fixed = ("plan", "plan_title", "plan_revision", "company", "department", "work_date",
                     "work_kind")
            if any(self.get(key) != previous.get(key) for key in fixed):
                deny()
            if self.projects_json != previous.projects_json and not allows_projects(self):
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
    from rehab.charge_access import checked
    doc = checked(PLAN, rule(identifier, name, "排班计划"), lock=lock)
    access(doc.company, doc.department)
    return doc


def person_choice(name):
    from rehab.roster_console import readable_users
    names = readable_users([name])
    if name not in names:
        deny()
    return dict(value=name, label=names[name])


def project_choice(name):
    from rehab.roster_console import project_labels
    names = project_labels([name])
    if name not in names:
        deny()
    return dict(value=name, label=names[name])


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


@business_whitelist(methods=["GET"])
def options():
    from rehab.roster_console import get_options
    return get_options()


@business_whitelist(methods=["GET"])
def choices(company, kind, search=""):
    from rehab.roster_console import search_options
    return search_options(company, "person" if kind == "staff" else kind, search)


@business_whitelist(methods=["GET"])
def directory(company="", department="", therapist="", week="", search="", enabled=None, page=1, page_size=20):
    from rehab.roster_console import get_plans
    result = get_plans(company, department, therapist, search, enabled, week, page, page_size)
    return dict(rows=result["data"], total=result["total"])


@business_whitelist(methods=["GET"])
def detail(name):
    from rehab.roster_console import get_plan
    return get_plan(name)


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def save(values, name=None, expected=None):
    from rehab.roster_console import save_plan
    values = rule(parse_object, values, "排班计划")
    result = save_plan(dict(values, name=name, modified=expected, reason=values.get("reason") or "旧排班工作台维护计划"))
    return detail(result["name"])


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def set_enabled(name, expected, enabled, reason):
    from rehab.roster_console import set_enabled as native_set_enabled
    return native_set_enabled(dict(name=name, modified=expected, enabled=cint(enabled), reason=reason))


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


def project_slot(slot, projects, evidence, *, starts_at=None):
    with writing(SHIFT):
        for project in projects:
            frappe.get_doc(dict(doctype=SHIFT, therapist=slot.therapist, company=slot.company, department=slot.department,
                                therapy_type=project, starts_at=starts_at or slot.starts_at, ends_at=slot.ends_at, credential_reference=evidence,
                                roster_slot=slot.name, enabled=1)).insert(ignore_permissions=True)


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def generate(name, expected, starts_on, ends_on, therapists, preview_token=None):
    # Legacy clients must use the same reviewed, session-bound generation intent.
    from rehab.roster_console import confirm_generation
    cached = frappe.cache.get_value("rehab_roster_preview:" + str(preview_token or ""))
    intent = cached.get("intent", {}) if cached else {}
    people = frappe.parse_json(therapists)
    if (intent.get("name"), intent.get("modified"), intent.get("starts_on"), intent.get("ends_on"), sorted(intent.get("therapists", []))) != (name, expected, starts_on, ends_on, sorted(people or [])):
        frappe.throw("请在新前端排班计划管理中预览并确认生成，已有明细保持不变。")
    return confirm_generation(dict(token=preview_token))


@business_whitelist(methods=["GET"])
def history(name, page=1, page_size=10):
    from rehab.roster_console import get_generated
    result = get_generated(name, page, page_size)
    return dict(rows=result["data"], total=result["total"])
