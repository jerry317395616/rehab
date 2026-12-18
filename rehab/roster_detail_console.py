"""Native roster-detail views and reviewed, atomic changes to derived availability."""
import json
from datetime import timedelta
from html import unescape
import re
import frappe
from frappe.utils import get_datetime, getdate, now_datetime
from rehab import charge_access as A, roster_api as R, roster_console as C, staff_project_scope as S
from rehab.roster_permissions import department_scope, roster_department_scope
from rehab.roster_rules import AVAILABLE, KINDS, period
from rehab.scheduling_rules import interval
from rehab.scheduling_writes import atomic_task_action, controlled_write
from rehab.roster_change_guard import changing, SLOT_KEYS, SHIFT_KEYS, signature

WRITABLE = ("therapist", "starts_at", "ends_at", "enabled")
ACTIONS = {"adjust": "调整时段", "replace": "替班", "swap": "换班", "disable": "停用", "enable": "恢复",
           "projects": "调整可安排项目"}


def access(write=False):
    C.access(doctype=R.SLOT)
    if write:
        A.require(R.SLOT, "write")
        if not set(WRITABLE).issubset(A.fields(R.SLOT, WRITABLE, "write")):
            A.fail("缺少排班明细字段修改权限。", frappe.PermissionError)


def editable(doc=None):
    return bool(set(WRITABLE).issubset(A.fields(R.SLOT, WRITABLE, "write")) and A.can(R.SLOT, "write", doc)
                and (not doc or get_datetime(doc.starts_at) > now_datetime()))


def active(doc):
    return doc.enabled is None or bool(doc.enabled)


def project_editable(doc):
    return bool(active(doc) and doc.work_kind in AVAILABLE and get_datetime(doc.ends_at) > now_datetime()
                and "projects_json" in A.fields(R.SLOT, ("projects_json",), "write")
                and A.can(R.SLOT, "write", doc))


def visible_plan(name):
    return bool(A.can(R.PLAN, "read") and set(C.FIELDS).issubset(A.fields(R.PLAN, C.FIELDS)) and A.query(R.PLAN, fields=["name"], filters={"name": name}, limit=1))


def presentation(docs):
    from rehab.roster_absence import calendar
    from rehab.roster_absence_rules import remaining
    users = C.readable_users([u for d in docs for u in (d.therapist, d.generated_for)])
    projects = C.project_labels({p for d in docs for p in json.loads(d.projects_json)})
    work = [d for d in docs if active(d) and d.work_kind in AVAILABLE]
    sources = calendar([(d.company, d.therapist) for d in work], min(get_datetime(d.starts_at) for d in work), max(get_datetime(d.ends_at) for d in work)) if work else {}
    result = []
    for d in docs:
        start, end = get_datetime(d.starts_at), get_datetime(d.ends_at)
        impacts = [dict(kind=r["kind"], starts_at=str(max(start, r["start"])), ends_at=str(min(end, r["end"])), uncertain=r["uncertain"]) for r in sources.get((d.company, d.therapist), []) if r["start"] < end and r["end"] > start]
        windows = list(remaining(start, end, [(get_datetime(r["starts_at"]), get_datetime(r["ends_at"])) for r in impacts])) if active(d) and d.work_kind in AVAILABLE else []
        value = {k: d.get(k) for k in ("name", "plan", "plan_title", "plan_revision", "company", "department", "therapist", "work_kind", "credential_reference")}
        value.update(modified=str(d.modified), work_date=str(d.work_date), starts_at=str(d.starts_at), ends_at=str(d.ends_at), enabled=int(active(d)), person=users.get(d.therapist, d.therapist), original_person=users.get(d.generated_for, "无权查看" if d.generated_for else "未登记"),
                     projects=[dict(value=p, label=projects.get(p, p)) for p in json.loads(d.projects_json)], can_edit=editable(d),
                     can_edit_projects=project_editable(d),
                     progress="Ended" if end <= now_datetime() else "Ongoing" if start <= now_datetime() else "Pending",
                     hr_impacts=impacts, available_periods=[dict(starts_at=str(a), ends_at=str(b)) for a, b in windows], available_minutes=int(sum((b-a).total_seconds()/60 for a,b in windows)))
        result.append(value)
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_options():
    access()
    today = getdate(); monday = today - timedelta(days=today.weekday())
    return A.no_store(dict(**C.organization_choices(), site_today=str(today), site_timezone=frappe.get_system_settings("time_zone"), starts_on=str(monday), ends_on=str(monday+timedelta(days=6)), can_write=department_scope() != () and editable(), can_create=False))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_slots(starts_on=None, ends_on=None, company="", department="", keyword="", plan="", work_kind="", enabled="", current=1, page_size=20):
    access()
    today = getdate(); monday = today - timedelta(days=today.weekday())
    try:
        start, end = period(starts_on or monday, ends_on or monday+timedelta(days=6))
    except ValueError as error:
        A.fail(str(error))
    if (end-start).days > 366:
        A.fail("查询范围最多 367 天，请缩小日期范围。")
    filters = dict(work_date=["between", [start, end]])
    for dt, field, value in (("Company", "company", company), ("Medical Department", "department", department)):
        if value:
            filters[field] = A.checked(dt, value).name
    if plan:
        filters["plan"] = A.text(plan)
    if enabled not in (None, ""):
        filters["enabled"] = A.integer(enabled, 0, 1)
    if work_kind:
        if not isinstance(work_kind, str) or work_kind not in KINDS:
            A.fail("工作类型无效。")
        filters["work_kind"] = work_kind
    scoped_search = bool(keyword and department_scope() is not None)
    if keyword and not scoped_search:
        from rehab.staff_project_console import visible_users
        filters["therapist"] = ["in", [r.name for r in visible_users(A.text(keyword, 120))]]
    fields = ["name", "therapist"] if scoped_search else ["name"]
    rows = A.query(R.SLOT, fields=fields, filters=filters, order_by="work_date,starts_at,name", limit=None)
    if scoped_search:
        keyword = A.text(keyword, 120).casefold()
        labels = C.readable_users([row.therapist for row in rows])
        rows = [row for row in rows if C.matches_person(row.therapist, labels.get(row.therapist, ""), keyword)]
    size = A.integer(page_size); start = (A.integer(current, 1, 1000000)-1)*size
    return A.no_store(dict(data=presentation([frappe.get_doc(R.SLOT, r.name) for r in rows[start:start+size]]), total=len(rows), success=True))


def busy(doc, lock=False, projects=None):
    start, end = get_datetime(doc.starts_at), get_datetime(doc.ends_at)
    suffix = " for update nowait" if lock else ""
    project_filter = " and t.therapy_type in %s" if projects is not None else ""
    args = (doc.therapist, doc.therapist, end, start)
    if projects is not None:
        args += (tuple(projects),)
    tasks = frappe.db.sql("select distinct t.name from `tabRehab Treatment Task` t left join `tabRehab Task Collaborator` c on c.parent=t.name and c.parenttype='Rehab Treatment Task' where (t.assigned_to=%s or c.therapist=%s) and t.status in ('Scheduled','Accepted') and t.starts_at<%s and t.ends_at>%s"+project_filter+" order by t.name"+suffix, args, pluck=True)
    from rehab.native_calendar import appointments, therapy_sessions
    return dict(tasks=tasks, appointments=bool(appointments([], [doc.therapist], start, end, lock, 1)), sessions=bool(therapy_sessions([], [doc.therapist], start, end, lock, 1)))


def related(doc):
    messages = list(frappe.local.message_log or [])
    try:
        state = busy(doc)
    except (frappe.ValidationError, frappe.PermissionError) as error:
        frappe.local.message_log = messages
        return dict(has_occupancy=True, records=[], notice=str(error), unknown=True)
    rows = []
    fields = ("starts_at", "ends_at", "status")
    if state["tasks"] and A.can("Rehab Treatment Task", "read") and set(fields).issubset(A.fields("Rehab Treatment Task", fields)):
        rows += [dict(kind="Treatment Task", **r) for r in A.query("Rehab Treatment Task", fields=["name", *fields], filters={"name": ["in", state["tasks"]]}, limit=100, order_by="starts_at")]
    practitioners = frappe.get_all("Healthcare Practitioner", filters={"user_id": doc.therapist}, pluck="name")
    start, end = get_datetime(doc.starts_at), get_datetime(doc.ends_at)
    for dt, date_field, time_field, fields in (
        ("Patient Appointment", "appointment_date", "appointment_time", ("appointment_date", "appointment_time", "duration", "status", "appointment_based_on_check_in")),
        ("Therapy Session", "start_date", "start_time", ("start_date", "start_time", "duration")),
    ):
        if not practitioners or not A.can(dt, "read") or not set(fields).issubset(A.fields(dt, fields)):
            continue
        filters = {"practitioner": ["in", practitioners], date_field: ["between", [start.date(), end.date()]]}
        if dt == "Therapy Session":
            filters["docstatus"] = ["!=", 2]
        else:
            from rehab.native_calendar import INACTIVE
            filters["status"] = ["not in", INACTIVE]
        for record in A.query(dt, fields=["name", *fields], filters=filters, limit=100):
            if dt == "Patient Appointment":
                from rehab.native_calendar import appointment_period
                left, right = appointment_period(record)
            else:
                left = get_datetime(str(record[date_field])+" "+str(record[time_field]))
                right = left+timedelta(minutes=float(record.duration))
            if left < end and right > start:
                rows.append(dict(kind=dt, name=record.name, starts_at=str(left), ends_at=str(right), status=record.get("status") or "已登记"))
    # The occupancy guard also covers records the operator cannot read. Never
    # expose patients or hidden native calendar identifiers through this view.
    return dict(has_occupancy=bool(state["tasks"] or state["appointments"] or state["sessions"]), records=rows, native_appointment_occupancy=state["appointments"], native_session_occupancy=state["sessions"])


def historical_people(values):
    names = C.readable_users(values)
    # Native Version may retain User titles rather than link identifiers. Resolve
    # only unique current titles, then apply the same native source visibility.
    if A.can("User", "read") and "full_name" in A.fields("User", ("full_name",)):
        matches = frappe.get_all("User", filters={"full_name": ["in", list(values)]}, fields=["name", "full_name"])
        unique = [r for r in matches if sum(m.full_name == r.full_name for m in matches) == 1]
        visible = C.readable_users([r.name for r in unique])
        for row in unique:
            if row.name in visible:
                names.setdefault(row.full_name, visible[row.name])
    return names


def history(doc):
    events = []
    labels = {"therapist": "实际人员", "starts_at": "开始时间", "ends_at": "结束时间", "enabled": "启用状态"}
    for entry in frappe.get_all("Version", filters={"ref_doctype": R.SLOT, "docname": doc.name}, fields=["name", "owner", "creation", "data"], order_by="creation desc", limit_page_length=100):
        changed = {key: (old,new) for key,old,new in json.loads(entry.data).get("changed", [])}
        if "audit_json" not in changed:
            continue
        audit = json.loads(changed["audit_json"][1]); changes = []
        for key in labels:
            if key not in changed:
                continue
            before, after = changed[key]
            if key == "therapist":
                names = historical_people([before, after]); before, after = names.get(before, "无权查看"), names.get(after, "无权查看")
            if key == "enabled":
                before, after = ("启用" if before else "停用"), ("启用" if after else "停用")
            changes.append(dict(field=labels[key], before=str(before), after=str(after)))
        if audit.get("action") == "projects" and "projects_json" in changed:
            before, after = [json.loads(value) for value in changed["projects_json"]]
            project_names = C.project_labels(set(before + after))
            changes.append(dict(field="可安排项目",
                                before="、".join(project_names.get(p, "无权查看") for p in before),
                                after="、".join(project_names.get(p, "无权查看") for p in after)))
            changes.append(dict(field="生效时间", before="—", after=audit["effective_from"]))
            if audit.get("evidence"):
                changes.append(dict(field="新增项目资质核验依据", before="—", after=audit["evidence"]))
        events.append(dict(name=entry.name, creation=str(entry.creation), actor=entry.owner, content=ACTIONS.get(audit.get("action"), audit.get("action", "变更"))+"："+audit.get("reason", ""), changes=changes))
    if not events:
        events = [dict(name=r.name, creation=str(r.creation), actor=r.owner, content=unescape(re.sub("<[^>]+>", "", r.content or "")), changes=[]) for r in frappe.get_all("Comment", filters={"reference_doctype": R.SLOT, "reference_name": doc.name, "comment_type": "Edit"}, fields=["name", "creation", "owner", "content"], order_by="creation desc", limit_page_length=100)]
    events.append(dict(name="generated", creation=str(doc.creation), actor=doc.owner, content=f"由来源计划第 {doc.plan_revision} 版生成；保留原始来源快照。", changes=[]))
    return events


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def get_detail(name):
    access(); doc = A.checked(R.SLOT, name)
    row = presentation([doc])[0]
    projects = {p["value"]: p["label"] for p in row["projects"]}
    coverage = [dict(value=r.therapy_type, label=projects[r.therapy_type],
                     starts_at=str(r.starts_at), ends_at=str(r.ends_at))
                for r in frappe.get_all(R.SHIFT, filters={"roster_slot": doc.name, "enabled": 1},
                                        fields=["therapy_type", "starts_at", "ends_at"], order_by="starts_at,name")
                if r.therapy_type in projects]
    return A.no_store(dict(row=row, project_coverage=coverage, related=related(doc),
                           history=history(doc), can_view_plan=visible_plan(doc.plan)))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def project_options(name, keyword=""):
    access()
    doc = A.checked(R.SLOT, name, "write")
    if not project_editable(doc):
        A.fail("当前班次无法调整可安排项目。", frappe.PermissionError)
    from rehab.staff_project_console import project_label, project_rows
    return A.no_store([dict(value=r.name, label=project_label(r))
                       for r in project_rows(keyword=A.text(keyword, 120, empty=True), active=True)[:50]])


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def people(name, keyword=""):
    access(write=True); doc = A.checked(R.SLOT, name, "write")
    return A.no_store(C.people_options(doc.company, doc.department, keyword))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@roster_department_scope
def swap_options(name, keyword="", starts_on=None, ends_on=None):
    access(write=True); doc = A.checked(R.SLOT, name, "write")
    try:
        start, end = period(starts_on or doc.work_date, ends_on or getdate(doc.work_date)+timedelta(days=30))
    except ValueError as error:
        A.fail(str(error))
    if (end-start).days > 366:
        A.fail("候选日期范围最多 367 天。")
    filters = dict(company=doc.company, department=doc.department, therapist=["!=", doc.therapist], enabled=1, work_kind=["in", list(AVAILABLE)], work_date=["between", [start,end]], starts_at=[">", now_datetime()])
    scoped_search = bool(keyword and department_scope() is not None)
    if keyword and not scoped_search:
        from rehab.staff_project_console import visible_users
        filters["therapist"] = ["in", [r.name for r in visible_users(A.text(keyword, 120)) if r.name != doc.therapist]]
    fields = ["name", "therapist"] if scoped_search else ["name"]
    rows = A.query(R.SLOT, fields=fields, filters=filters, limit=None if scoped_search else 100, order_by="work_date,starts_at,name")
    if scoped_search:
        keyword = A.text(keyword, 120).casefold()
        labels = C.readable_users([row.therapist for row in rows])
        rows = [row for row in rows if C.matches_person(row.therapist, labels.get(row.therapist, ""), keyword)]
    docs = [frappe.get_doc(R.SLOT, row.name) for row in rows[:100]]
    names = C.readable_users([r.therapist for r in docs])
    return A.no_store([dict(value=r.name, label=f"{r.work_date} {names.get(r.therapist, r.therapist)} {str(r.starts_at)[11:16]}–{str(r.ends_at)[11:16]}", modified=str(r.modified)) for r in docs if editable(r)][:50])


def current_projection(doc, lock=False):
    names = frappe.db.sql("select name from `tabRehab Staff Shift` where roster_slot=%s and enabled=1 order by name"+(" for update nowait" if lock else ""), doc.name, pluck=True)
    shifts = [frappe.get_doc(R.SHIFT, n, for_update=lock) for n in names]
    expected = json.loads(doc.projects_json) if active(doc) else []
    start, end = get_datetime(doc.starts_at), get_datetime(doc.ends_at)
    if sorted(s.therapy_type for s in shifts) != sorted(expected) or any(
        (s.therapist, s.company, s.department) != (doc.therapist, doc.company, doc.department)
        or not start <= get_datetime(s.starts_at) < end or get_datetime(s.ends_at) != end
        or not s.credential_reference or not s.verified_by for s in shifts
    ):
        A.fail("明细与关联可用班次不一致，请核对来源记录。")
    return shifts


def normalize_intent(data):
    action = data.get("action")
    common = {"action", "name", "modified", "reason"}
    extras = {"adjust": {"starts_at", "ends_at"}, "replace": {"therapist", "evidence"}, "swap": {"second_name", "second_modified", "evidence", "second_evidence"}, "disable": set(), "enable": {"evidence"},
              "projects": {"projects", "effective_from", "evidence"}}
    if not isinstance(action, str) or action not in extras or set(data) - common - extras[action]:
        A.fail("变更类型或提交字段无效。", frappe.PermissionError)
    data["reason"] = C.note(data.get("reason"))
    return data


def compile_project_change(doc, data, lock=False):
    if not project_editable(doc):
        A.fail("只有未结束的启用工作班次可以调整项目。", frappe.PermissionError)
    start, end = get_datetime(doc.starts_at), get_datetime(doc.ends_at)
    now = now_datetime()
    started = start <= now
    requested = data.get("effective_from")
    if requested:
        if not started:
            A.fail("尚未开始的班次按班次开始时间生效。")
        try:
            effective, _ = interval(requested, end)
        except ValueError as error:
            A.fail(str(error))
        if effective < now:
            A.fail("生效时间已过，请重新选择，或选择确认时生效。")
    else:
        # Project shifts use the same minute precision as the booking engine.
        minute = now.replace(second=0, microsecond=0)
        effective = max(start, minute + timedelta(minutes=1) if minute < now else minute)
    if effective >= end:
        A.fail("生效时间须早于班次结束时间。")

    chosen = data.get("projects")
    if not isinstance(chosen, list) or not 1 <= len(chosen) <= 20:
        A.fail("请选择 1 至 20 个可安排项目。")
    projects = {A.text(name) for name in chosen}
    if len(projects) != len(chosen):
        A.fail("可安排项目不能重复。")
    previous = set(json.loads(doc.projects_json))
    added, removed = sorted(projects - previous), sorted(previous - projects)
    if not added and not removed:
        A.fail("可安排项目未发生变化。")
    if started and removed:
        A.fail("进行中的班次只允许追加可安排项目。")
    evidence = A.text(data.get("evidence"), 140) if added else ""

    shifts = current_projection(doc, lock)
    target = frappe.get_doc(doc.as_dict())
    target.projects_json = R.canonical(sorted(projects))
    target.audit_json = R.canonical(dict(
        action="projects", reason=data["reason"], effective_from=str(effective), evidence=evidence,
        sequence=json.loads(doc.audit_json or "{}").get("sequence", 0) + 1,
    ))
    target.flags.project_starts_at = effective
    target.flags.project_evidence = evidence
    A.require(R.SLOT, "write", target)
    labels = C.project_labels(previous | projects)
    issues, occupancy = [], dict(tasks=[], appointments=False, sessions=False)
    try:
        if added:
            C.check_projects(doc, doc.therapist, effective, end, added, lock)
        if removed:
            occupancy = busy(doc, lock, removed)
            if any(occupancy.values()):
                A.fail("移除项目涉及预约或治疗记录，请先核对并处理相应的改期或改派。")
    except (frappe.ValidationError, frappe.PermissionError) as error:
        issues.append(dict(name=doc.name, message=str(error)))

    before, after = presentation([doc, target])
    details = dict(
        added=[dict(value=p, label=labels.get(p, "无权查看")) for p in added],
        removed=[dict(value=p, label=labels.get(p, "无权查看")) for p in removed],
        effective_from=str(effective) if requested or not started else None,
        ends_at=str(end), affected_tasks=len(occupancy["tasks"]),
        native_occupancy=bool(occupancy["appointments"] or occupancy["sessions"]),
    )
    report = dict(action="projects", action_label=ACTIONS["projects"], project_change=details,
                  changes=[dict(name=doc.name, before=before, after=after)], issues=issues, can_confirm=not issues)
    # When effective on confirmation, the real start is recomputed under the
    # account and slot locks; the reviewed intent remains stable across seconds.
    state = dict(report=report, row=signature(doc, SLOT_KEYS),
                 shifts=[dict(signature(s, SHIFT_KEYS), modified=str(s.modified)) for s in shifts])
    return {doc.name: doc}, {doc.name: target}, [s for s in shifts if s.therapy_type in removed], report, C.digest(state)


def compile_change(data, lock=False):
    action = data["action"]
    access(write=action != "projects")
    names = {A.text(data.get("name")): data.get("modified")}
    if action == "swap":
        other = A.text(data.get("second_name"))
        if other in names:
            A.fail("请选择两条不同的明细。")
        names[other] = data.get("second_modified")
    first = {n: A.checked(R.SLOT, n, "write") for n in names}
    accounts = {d.therapist for d in first.values()}
    if action == "replace":
        person = A.text(data.get("therapist"))
        if department_scope() is None:
            A.checked("User", person)
        accounts.add(person)
    if lock:
        for user in sorted(accounts):
            S.lock_account(user)
    docs = {n: A.checked(R.SLOT, n, "write", lock=lock) for n in sorted(names)}
    for n, doc in docs.items():
        A.version(doc, names[n])
        if doc.therapist != first[n].therapist:
            A.fail("实际人员已经变化，请刷新后重新预览。", frappe.TimestampMismatchError)
        if action != "projects" and get_datetime(doc.starts_at) <= now_datetime():
            A.fail("已开始或结束的班次保留历史，只能查看。")
    original = docs[data["name"]]
    if action == "projects":
        return compile_project_change(original, data, lock)
    if action == "replace" and department_scope() is not None:
        C.check_person(data.get("therapist"), original.company, original.department)
    targets = {n: frappe.get_doc(d.as_dict()) for n,d in docs.items()}
    target = targets[original.name]
    if action == "adjust":
        if not active(original):
            A.fail("请先恢复班次，再调整时段。")
        try:
            start, end = interval(data.get("starts_at"), data.get("ends_at"))
        except ValueError as error:
            A.fail(str(error))
        if start.date() != getdate(original.work_date) or start <= now_datetime():
            A.fail("调整须在原日期内，且尚未开始。")
        if (start, end) == (get_datetime(original.starts_at), get_datetime(original.ends_at)):
            A.fail("请修改起止时间。")
        target.starts_at, target.ends_at = start, end
    elif action == "replace":
        if not active(original) or original.work_kind not in AVAILABLE or target.therapist == data["therapist"]:
            A.fail("请选择尚未开始的工作班次和另一名合格治疗师。")
        target.therapist = data["therapist"]
        target.credential_reference = A.text(data.get("evidence"))
    elif action == "swap":
        second = docs[data["second_name"]]
        if (original.company, original.department) != (second.company, second.department) or original.therapist == second.therapist or any(not active(d) or d.work_kind not in AVAILABLE for d in docs.values()):
            A.fail("换班须选择同一机构、科室下两名不同治疗师的启用工作班次。")
        target.therapist, targets[second.name].therapist = second.therapist, original.therapist
        target.credential_reference, targets[second.name].credential_reference = A.text(data.get("evidence")), A.text(data.get("second_evidence"))
    elif action == "disable":
        if not active(original):
            A.fail("班次已经停用。")
        target.enabled = 0
    elif action == "enable":
        if active(original):
            A.fail("班次已经启用。")
        target.enabled = 1
        if original.work_kind in AVAILABLE:
            target.credential_reference = A.text(data.get("evidence") or original.credential_reference)
    issues, shifts = [], []
    for name, doc in docs.items():
        projections = current_projection(doc, lock)
        shifts += projections
        after = targets[name]
        after.generated_for = doc.generated_for or doc.therapist
        if not after.credential_reference and projections:
            after.credential_reference = projections[0].credential_reference
        after.audit_json = R.canonical(dict(action=action, reason=data["reason"], sequence=json.loads(doc.audit_json or "{}").get("sequence", 0)+1))
        # Scope checks apply to both the record being changed and its new owner.
        A.require(R.SLOT, "write", after)
        messages = list(frappe.local.message_log or [])
        try:
            occupancy = busy(doc, lock)
            if any(occupancy.values()):
                A.fail("原班次有未关闭的治疗任务、协作任务或原生预约，请先处理对应业务。")
            if active(after):
                C.check_candidate(after, after.therapist, get_datetime(after.starts_at), get_datetime(after.ends_at), dict(kind=after.work_kind, projects=json.loads(after.projects_json)), lock, exclude_slots=tuple(docs))
        except (frappe.ValidationError, frappe.PermissionError) as error:
            issues.append(dict(name=name, message=str(error)))
        finally:
            frappe.local.message_log = messages
    before_values = {r["name"]: r for r in presentation(list(docs.values()))}
    after_values = {r["name"]: r for r in presentation(list(targets.values()))}
    report = dict(action=action, action_label=ACTIONS[action], changes=[dict(name=n, before=before_values[n], after=after_values[n]) for n in names], issues=issues, can_confirm=not issues)
    state = dict(report=report, rows={n: signature(d, SLOT_KEYS) for n,d in docs.items()}, shifts=[dict(signature(s, SHIFT_KEYS), modified=str(s.modified)) for s in shifts])
    return docs, targets, shifts, report, C.digest(state)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def preview_change(data):
    data = normalize_intent(A.payload(data, ("action", "name", "modified", "reason", "starts_at", "ends_at", "therapist", "evidence", "second_name", "second_modified", "second_evidence", "projects", "effective_from")))
    _, _, _, report, digest = compile_change(data)
    token = frappe.generate_hash(length=40)
    frappe.cache.set_value("rehab_roster_change:"+token, dict(user=frappe.session.user, sid=frappe.session.sid, intent=data, digest=digest), expires_in_sec=300)
    return A.no_store(dict(report, token=token))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
@roster_department_scope
def confirm_change(data):
    data = A.payload(data, ("token",)); token = A.text(data.get("token"), 40)
    cached = frappe.cache.get_value("rehab_roster_change:"+token)
    if not cached or (cached["user"], cached["sid"]) != (frappe.session.user, frappe.session.sid):
        A.fail("预览已失效，请重新预览。", frappe.PermissionError)
    docs, targets, shifts, report, digest = compile_change(cached["intent"], lock=True)
    if digest != cached["digest"] or not report["can_confirm"]:
        A.fail("排班或业务条件已变化，请重新预览并处理冲突。")
    apply_change(targets,shifts,report,cached["intent"]["reason"])
    frappe.cache.delete_value("rehab_roster_change:"+token)
    return A.no_store(dict(changed=list(targets), action=report["action"]))


def apply_change(targets,shifts,report,reason):
    project_change = report.get("project_change")
    with changing(list(targets.values()), shifts, project_change=bool(project_change)):
        with R.writing(R.SHIFT):
            for shift in shifts:
                shift.enabled = 0
                shift.save(ignore_permissions=True)
        with R.writing(R.SLOT):
            for row in targets.values():
                row.save(ignore_permissions=True)
                A.audit(row, ACTIONS[report["action"]], reason)
        for row in targets.values():
            if project_change:
                projects = [p["value"] for p in project_change["added"]]
                if projects:
                    start, evidence = row.flags.project_starts_at, row.flags.project_evidence
                    with C.projecting(row, projects, evidence, starts_at=start):
                        R.project_slot(row, projects, evidence, starts_at=start)
            elif active(row):
                projects = json.loads(row.projects_json)
                prior = {s.therapy_type: s.credential_reference for s in shifts if s.roster_slot == row.name}
                for project in projects:
                    evidence = prior.get(project, row.credential_reference) if report["action"] == "adjust" else row.credential_reference
                    with C.projecting(row, [project], evidence):
                        R.project_slot(row, [project], evidence)


def legacy_change(token, expected):
    cached = frappe.cache.get_value("rehab_roster_change:"+str(token or ""))
    if not cached or any(cached["intent"].get(k) != v for k,v in expected.items()):
        A.fail("请在新前端排班明细管理中预览并确认变更。")
    return confirm_change(dict(token=token))
