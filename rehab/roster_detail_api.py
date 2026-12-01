"""Versioned roster detail changes and replacement of real booking capacity."""
from rehab.function_access import business_whitelist

import json

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime

from rehab import roster_api as roster, staff_project_api, staff_project_scope
from rehab.admin_policy import canonical, identifier
from rehab.assessment_api import _query_for
from rehab.assessment_rules import validate_note
from rehab.care_catalog import check_version, rule
from rehab.native_calendar import appointments, therapy_sessions
from rehab.roster_rules import AVAILABLE, KINDS, period
from rehab.scheduling_rules import interval
from rehab.scheduling_writes import atomic_task_action, controlled_write

FIELDS = ("name", "plan", "plan_title", "plan_revision", "company", "department", "therapist", "work_date",
          "starts_at", "ends_at", "work_kind", "enabled", "modified")


def access(company=None, department=None):
    roster.access(company, department, route=roster.DETAIL_ROUTE)


def active(row):
    return row.enabled is None or bool(row.enabled)


def read(name, lock=False):
    access()
    from rehab.charge_access import checked
    row = checked(roster.SLOT, rule(identifier, name, "排班明细"), lock=lock)
    access(row.company, row.department)
    return row


def rows_for_ui(rows):
    from rehab.roster_absence import calendar
    from rehab.roster_absence_rules import remaining

    work = [row for row in rows if row.work_kind in AVAILABLE and active(row)]
    sources = calendar(((row.company, row.therapist) for row in work),
                       min(get_datetime(row.starts_at) for row in work),
                       max(get_datetime(row.ends_at) for row in work)) if work else {}
    people = {key: roster.person_choice(key)["label"] for row in rows
              for key in (row.therapist, row.get("modified_by")) if key}
    projects = {key: roster.project_choice(key)["label"] for row in rows for key in json.loads(row.projects_json)}
    result = []
    for row in rows:
        start, end = get_datetime(row.starts_at), get_datetime(row.ends_at)
        impacts = [
            dict(kind=KINDS[value["kind"]], start=str(max(start,value["start"])),
                 end=str(min(end,value["end"])), uncertain=value["uncertain"])
            for value in sources.get((row.company,row.therapist), ())
            if row.work_kind in AVAILABLE and active(row) and value["start"]<end and value["end"]>start
        ]
        minutes = sum((right-left).total_seconds()/60 for left,right in remaining(
            start, end, [(get_datetime(value["start"]),get_datetime(value["end"])) for value in impacts]
        )) if row.work_kind in AVAILABLE and active(row) else 0
        result.append(dict({field: str(row.get(field)) if field in ("work_date", "starts_at", "ends_at", "modified") else row.get(field)
              for field in FIELDS}, enabled=int(active(row)), person=people[row.therapist],
             last_change=json.loads(row.audit_json or "{}"), operator=people.get(row.get("modified_by")), work_label=KINDS[row.work_kind],
             projects=[projects[key] for key in json.loads(row.projects_json)], hr_impacts=impacts, available_minutes=minutes))
    return result


@business_whitelist(methods=["GET"])
def options():
    from rehab.roster_detail_console import get_options
    return get_options()


@business_whitelist(methods=["GET"])
def directory(starts_on=None, ends_on=None, company="", department="", staff_search="", work_kind="", enabled="", page=1, page_size=20):
    from rehab.roster_detail_console import get_slots
    result = get_slots(starts_on, ends_on, company, department, staff_search, "", work_kind, enabled, page, page_size)
    return dict(rows=result["data"], total=result["total"])


@business_whitelist(methods=["GET"])
def detail(name):
    from rehab.roster_detail_console import get_detail
    result = get_detail(name)
    return dict(slot=result["row"], events=result["history"])


def locked(entries):
    before = {name: read(name) for name in entries}
    for person in sorted({row.therapist for row in before.values()}):
        staff_project_scope.lock_account(person)
    result = {}
    for name in sorted(entries):
        row = read(name, lock=True)
        check_version(row, entries[name])
        if before[name].therapist != row.therapist:
            frappe.throw("责任人员已变化，请刷新明细后重试。", frappe.TimestampMismatchError)
        if get_datetime(row.starts_at) <= now_datetime():
            frappe.throw("已经开始的排班明细保留供历史查询。")
        result[name] = row
    return result


def protect_booking(row):
    start, end = get_datetime(row.starts_at), get_datetime(row.ends_at)
    if frappe.db.sql(
        """SELECT name FROM `tabRehab Treatment Task` WHERE assigned_to=%s
           AND status IN ('Scheduled','Accepted') AND starts_at<%s AND ends_at>%s LIMIT 1 FOR UPDATE""",
        (row.therapist, end, start),
    ) or appointments([], [row.therapist], start, end, True, 1) or therapy_sessions([], [row.therapist], start, end, True, 1):
        frappe.throw("该班次仍有治疗排程或原生预约，请先办理改期、转派或取消。")


def current_projection(row):
    names = frappe.db.sql(
        f"""SELECT name FROM `tab{roster.SHIFT}`
            WHERE roster_slot=%s AND enabled=1 ORDER BY name FOR UPDATE""",
        (row.name,), pluck=True,
    )
    existing = [frappe.get_doc(roster.SHIFT, name, for_update=True) for name in names]
    projects = json.loads(row.projects_json)
    expected = projects if active(row) else []
    if sorted(shift.therapy_type for shift in existing) != sorted(expected) or any(
        any(shift.get(field) != row.get(field) for field in ("therapist", "company", "department", "starts_at", "ends_at"))
        or not shift.credential_reference or not shift.verified_by for shift in existing
    ):
        frappe.throw("明细与现有资质班次不一致，请核对原始投影。")
    evidence = row.credential_reference or (existing[0].credential_reference if existing else None)
    return existing, evidence


def assert_target(row, therapist, start, end, projects, evidence, exclude):
    from rehab.admin_qualification import assert_current

    if not staff_project_scope.can_use_account(therapist, row.company):
        frappe.throw("排班人员须为当前机构已启用的康复治疗师。")
    roster.assert_open_slot(therapist, start, end, exclude)
    if projects:
        from rehab.roster_absence import assert_available
        assert_available(row.company, therapist, start, end, True)
        rule(validate_note, evidence, "已核验资质依据", required=True, maximum=140)
    for project in projects:
        staff_project_api.require_project(project, grant=True)
        assert_current(therapist, row.company, row.department, project, start, end, lock=True)


def retire(projections):
    with roster.writing(roster.SHIFT):
        for shift in projections:
            shift.enabled = 0
            shift.save(ignore_permissions=True)


def store(row, action, note, **values):
    row.generated_for = row.generated_for or row.therapist
    sequence = json.loads(row.audit_json or "{}").get("sequence", 0) + 1
    row.update(dict(values, audit_json=canonical(dict(action=action, reason=note, sequence=sequence))))
    with roster.writing(roster.SLOT):
        row.save(ignore_permissions=True)
    return row


def note(value):
    return rule(validate_note, value, "变更原因", required=True, maximum=400)


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def adjust(name, expected, starts_at, ends_at, reason, preview_token=None):
    from rehab.roster_detail_console import legacy_change
    return legacy_change(preview_token, dict(action="adjust", name=name, modified=expected, starts_at=starts_at, ends_at=ends_at, reason=reason))


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def set_enabled(name, expected, enabled, reason, preview_token=None):
    from rehab.roster_detail_console import legacy_change
    return legacy_change(preview_token, dict(action="enable" if cint(enabled) else "disable", name=name, modified=expected, reason=reason))


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def swap(first, first_expected, second, second_expected, reason, first_evidence, second_evidence, preview_token=None):
    from rehab.roster_detail_console import legacy_change
    return legacy_change(preview_token, dict(action="swap", name=first, modified=first_expected, second_name=second, second_modified=second_expected, reason=reason, evidence=first_evidence, second_evidence=second_evidence))
