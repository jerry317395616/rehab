"""Versioned roster detail changes and replacement of real booking capacity."""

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


@frappe.whitelist(methods=["GET"])
def options():
    return roster.organization_options(roster.DETAIL_ROUTE)


@frappe.whitelist(methods=["GET"])
def directory(starts_on=None, ends_on=None, company="", department="", staff_search="", work_kind="",
              enabled="", page=1, page_size=20):
    access(company, department)
    today = getdate()
    start, end = rule(period, starts_on or today, ends_on or today)
    if (end-start).days > 366:
        frappe.throw("查询范围最多 367 天，请缩小日期范围。")
    where = ["s.work_date BETWEEN %s AND %s"]
    params = [start, end]
    from rehab.charge_access import query as native_query
    visible = [r.name for r in native_query(roster.SLOT, fields=["name"], limit=None)]
    where.append("s.name IN %s")
    params.append(tuple(visible) or ("__unreadable__",))
    for dt, field, value in (("Company", "company", company), ("Medical Department", "department", department)):
        where.append(f"s.{field} IN (" + _query_for(dt, frappe.session.user).replace("%", "%%") + ")")
        if value:
            where.append(f"s.{field}=%s")
            params.append(value)
    if work_kind:
        if work_kind not in KINDS:
            frappe.throw("工作类型无效。")
        where.append("s.work_kind=%s")
        params.append(work_kind)
    if enabled not in ("", None):
        if str(enabled) not in ("0", "1"):
            frappe.throw("启用状态无效。")
        where.append("COALESCE(s.enabled,1)=%s")
        params.append(cint(enabled))
    if staff_search:
        where.append("EXISTS (SELECT 1 FROM tabUser u WHERE u.name=s.therapist AND u.full_name LIKE %s)")
        params.append(staff_project_api.search_pattern(staff_search))
    query = f" FROM `tab{roster.SLOT}` s WHERE " + " AND ".join(where)
    size = max(1, min(cint(page_size) or 20, 100))
    offset = (max(1, cint(page))-1)*size
    rows = frappe.db.sql("SELECT s.*" + query + " ORDER BY s.work_date DESC,s.starts_at,s.name LIMIT %s OFFSET %s",
                         (*params, size, offset), as_dict=True)
    return dict(rows=rows_for_ui(rows), total=frappe.db.sql("SELECT COUNT(*)" + query, params)[0][0])


@frappe.whitelist(methods=["GET"])
def detail(name):
    slot = read(name)
    versions = frappe.get_all("Version", filters={"ref_doctype": roster.SLOT, "docname": slot.name},
                              fields=["name", "owner", "creation", "data"], order_by="creation desc,name desc",
                              limit_page_length=100)
    events = []
    for entry in versions:
        changed = {key: (old, new) for key, old, new in json.loads(entry.data).get("changed", [])}
        if "audit_json" not in changed:
            continue
        audit = json.loads(changed["audit_json"][1])
        people = changed.get("therapist")
        events.append(dict(name=entry.name, operator=roster.person_choice(entry.owner)["label"],
                           occurred_at=str(entry.creation), action=audit["action"], reason=audit["reason"],
                           previous_person=roster.person_choice(people[0])["label"] if people else None,
                           person=roster.person_choice(people[1])["label"] if people else None,
                           starts_at=changed.get("starts_at"), ends_at=changed.get("ends_at"),
                           enabled=changed.get("enabled")))
    return dict(slot=rows_for_ui([slot])[0], events=events)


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


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def adjust(name, expected, starts_at, ends_at, reason):
    row = locked({name: expected})[name]
    if not active(row):
        frappe.throw("请先启用排班明细。")
    start, end = rule(interval, starts_at, ends_at)
    if start.date() != getdate(row.work_date) or start <= now_datetime():
        frappe.throw("调整后须在原班次日期内，且开始时间晚于当前时间。")
    why = note(reason)
    if (start, end) == (get_datetime(row.starts_at), get_datetime(row.ends_at)):
        frappe.throw("请修改开始或结束时间。")
    protect_booking(row)
    projections, evidence = current_projection(row)
    projects = json.loads(row.projects_json)
    assert_target(row, row.therapist, start, end, projects, evidence, (row.name,))
    retire(projections)
    store(row, "Adjust", why, starts_at=start, ends_at=end, credential_reference=evidence)
    roster.project_slot(row, projects, evidence)
    return rows_for_ui([row])[0]


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def set_enabled(name, expected, enabled, reason):
    row = locked({name: expected})[name]
    if str(enabled) not in ("0", "1") or active(row) == bool(cint(enabled)):
        frappe.throw("请选择与当前不同的启用状态。")
    why = note(reason)
    projections, evidence = current_projection(row)
    projects = json.loads(row.projects_json)
    if cint(enabled):
        assert_target(row, row.therapist, row.starts_at, row.ends_at, projects, evidence, (row.name,))
        store(row, "Enable", why, enabled=1, credential_reference=evidence)
        roster.project_slot(row, projects, evidence)
    else:
        protect_booking(row)
        retire(projections)
        store(row, "Disable", why, enabled=0, credential_reference=evidence)
    return rows_for_ui([row])[0]


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def swap(first, first_expected, second, second_expected, reason, first_evidence, second_evidence):
    if first == second:
        frappe.throw("请选择两条不同的明细。")
    rows = locked({first: first_expected, second: second_expected})
    left, right = rows[first], rows[second]
    if (left.company, left.department) != (right.company, right.department):
        frappe.throw("仅支持同一机构和科室内换班。")
    if left.therapist == right.therapist or any(not active(row) or row.work_kind not in AVAILABLE for row in (left, right)):
        frappe.throw("请选择两名不同治疗师的已启用上班或值班明细。")
    why = note(reason)
    evidence_left = rule(validate_note, first_evidence, "接替第一班次的已核验资质依据", required=True, maximum=140)
    evidence_right = rule(validate_note, second_evidence, "接替第二班次的已核验资质依据", required=True, maximum=140)
    changes = [(left, right.therapist, evidence_left), (right, left.therapist, evidence_right)]
    checked = []
    for row, person, evidence in changes:
        protect_booking(row)
        projections, _ = current_projection(row)
        projects = json.loads(row.projects_json)
        assert_target(row, person, row.starts_at, row.ends_at, projects, evidence, (first, second))
        checked.append((row, person, evidence, projects, projections))
    for _, _, _, _, projections in checked:
        retire(projections)
    for row, person, evidence, _, _ in checked:
        store(row, "Swap", why, therapist=person, credential_reference=evidence)
    for row, _, evidence, projects, _ in checked:
        roster.project_slot(row, projects, evidence)
    return dict(rows=rows_for_ui([left, right]))
