"""Assessment handoffs, exceptions and cross-discipline contributions on authorized tasks."""

import json

import frappe
from frappe.utils import nowdate

from rehab import assessment_api as tasks, assessment_routing as routing
from rehab import charge_access as access, intake_hub as ledger
from rehab import workbench_v15_store as entries, workbench_v15_tasks as handoff
from rehab.assessment_rules import ACTIVE_STATES, digest
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, request_key
from rehab.role_catalog import PHYSICIAN, THERAPIST
from rehab.screening_api import atomic

EVENT = "assessment_team_event"
TRANSFER = "assessment_transfer"
REASONS = ("患者暂不能配合", "患者拒绝", "病情变化", "人员或设备不可用", "其他")


def _log(task, lock=False):
    records = frappe.db.sql(
        """select name,actor,creation,request_id,request_digest,extra_json
           from `tabRehab Patient Operation` where action=%s and target=%s and patient=%s
           and encounter_key=%s order by creation,name"""
        + (" for update" if lock else ""),
        (EVENT, task.name, task.patient, handoff.encounter(task)),
        as_dict=True,
    )
    return records


def _pending(task, lock=False):
    if task.status not in ACTIVE_STATES:
        return None
    if not lock:
        found = handoff.pending(task)
        return found[0] if found else None
    rows = frappe.db.sql(
        """select name,payload from `tabRehab Workbench Entry`
            where kind=%s and source=%s and state='Pending' order by creation desc,name desc for update""",
        (TRANSFER, task.name),
        as_dict=True,
    )
    return next((r for r in rows if entries.body(r)["version"] == str(task.modified)), None)


def state(task, lock=False):
    return _fold(task, _log(task, lock), _pending(task, lock))


def _fold(task, records, transfer):
    events = []
    issue = invitation = None
    for row in records:
        v = dict(json.loads(row.extra_json), id=row.name, actor=row.actor, at=str(row.creation))
        events.append(v)
        if v["action"] == "issue":
            issue = v
        elif v["action"] == "resolve":
            issue = None
        elif v["action"] == "invite":
            invitation = v
        elif v["action"] in ("reply", "withdraw"):
            invitation = None
    return dict(
        events=events,
        issue=issue,
        invite=invitation,
        transfer=transfer.name if transfer else None,
        version=digest(
            [
                task.name,
                str(task.modified),
                [r.name for r in records],
                transfer.name if transfer else "",
            ]
        ),
    )


def guard_save(task, submit):
    if not handoff.encounter(task):
        return
    from rehab.assessment_self import guard_edit
    guard_edit(task)
    from rehab.assessment_capture import guard_edit as guard_capture
    guard_capture(task)
    if _pending(task, True):
        frappe.throw("评估正在交接，接收人确认或负责人撤回后再填写。")
    if submit and _fold(task, _log(task, True), None)["issue"]:
        frappe.throw("本项评估有未处理的异常，请先记录处理结果。")


def _worker(name, lock=False):
    doc = tasks._read_task(access.text(name), lock)
    if (
        doc.assigned_to != frappe.session.user
        or doc.assigned_role not in tasks._roles()
        or not handoff.encounter(doc)
        or doc.status not in (*ACTIVE_STATES, "Completed")
    ):
        tasks._deny()
    handoff.active_visit(doc)
    if (
        lock
        and doc.stage == "Initial"
        and doc.patient_encounter
        and frappe.db.get_value("Patient Encounter", doc.patient_encounter, "docstatus")
    ):
        frappe.throw("门诊接诊已结束，无法再变更协作记录。")
    return doc


def _doctor(name, key, patient, lock=False):
    from rehab import initial_assessment, physician_chart

    visit = initial_assessment._visit(key, patient, True)
    doc = tasks._read_task(access.text(name), lock)
    physician_chart.check_link(doc, visit)
    if doc.stage != "Initial" or doc.status not in (*ACTIVE_STATES, "Completed"):
        tasks._deny()
    return doc


def _check_version(doc, p):
    value = state(doc, True)
    if value["version"] != p.get("version"):
        frappe.throw("评估任务、协作意见或处理状态已更新，请重新载入。")
    return value


def _note(value, label):
    return tasks._rule(tasks.validate_note, value, label, True, 1500)


def _record(task, data, p):
    rid = request_key(EVENT, p.get("request_id"))
    ledger.append(
        EVENT,
        task.name,
        rid,
        data,
        person=task.patient,
        encounter=handoff.encounter(task),
        stamp=digest(p),
    )


@business_whitelist(methods=["GET"])
def task_state(name):
    return access.no_store(state(_worker(name)))


@business_whitelist(methods=["POST"])
@atomic
def record(data):
    p = access.payload(
        data,
        {
            "name",
            "key",
            "patient",
            "action",
            "version",
            "note",
            "reason",
            "plan",
            "discipline",
            "request_id",
        },
    )
    actor_lock()
    op = p.get("action")
    if op in ("invite", "withdraw"):
        doc = _doctor(p.get("name"), p.get("key"), p.get("patient"), True)
    else:
        doc = _worker(p.get("name"), True)
    previous = _log(doc, True)
    if any(
        r.request_id == request_key(EVENT, p.get("request_id")) and r.request_digest == digest(p)
        for r in previous
    ):
        return access.no_store(state(doc, True))
    current = _check_version(doc, p)
    if current["transfer"]:
        frappe.throw("交接中暂不能办理，请先确认或撤回交接。")
    entry = dict(action=op, note=_note(p.get("note"), "办理说明"))
    if op == "issue":
        if current["issue"] or doc.status not in ACTIVE_STATES or p.get("reason") not in REASONS:
            frappe.throw("当前状态或异常类型不允许登记。")
        entry.update(reason=p["reason"], plan=_note(p.get("plan"), "后续安排"))
    elif op == "resolve":
        if not current["issue"] or doc.status not in ACTIVE_STATES:
            frappe.throw("没有待处理的异常。")
        entry["source"] = current["issue"]["id"]
    elif op == "invite":
        from rehab import initial_assessment as initial

        if doc.assigned_to == frappe.session.user or current["invite"]:
            frappe.throw("请邀请本次初评的其他执行人员，同一任务一次只能有一项待反馈。")
        snapshot = initial._snapshot(initial._visit(p["key"], p["patient"], True), p["key"], True)[
            0
        ]
        if snapshot["confirmed"]:
            frappe.throw("综合评定已经确认，不能追加征集。")
        entry.update(discipline=access.text(p.get("discipline"), 60), recipient=doc.assigned_to)
    elif op in ("reply", "withdraw"):
        if not current["invite"] or (
            op == "withdraw" and current["invite"]["actor"] != frappe.session.user
        ):
            tasks._deny()
        if op == "reply" and current["invite"]["actor"] == frappe.session.user:
            tasks._deny()
        entry.update(source=current["invite"]["id"], discipline=current["invite"]["discipline"])
    else:
        tasks._deny()
    _record(doc, entry, p)
    return access.no_store(state(doc, True))


def _lead_task(name, lock=False):
    company, department = routing._lead()
    doc = frappe.get_doc(tasks.TASK, access.text(name), for_update=lock)
    if (
        (doc.company, doc.department) != (company, department)
        or doc.assigned_role != THERAPIST
        or not handoff.encounter(doc)
        or doc.status not in ACTIVE_STATES
        or doc.docstatus
    ):
        tasks._deny()
    return doc


def _eligible(doc, user):
    from rehab.assessment_context import require_initial_date

    handoff.active_visit(doc)
    if (
        doc.stage == "Initial"
        and doc.patient_encounter
        and frappe.db.get_value("Patient Encounter", doc.patient_encounter, "docstatus")
    ):
        frappe.throw("门诊接诊已结束，无法再改派。")
    require_initial_date(doc.patient_encounter, doc.stage, doc.due_date)
    handoff.eligible(doc, user)
    if doc.get("rule_context_json") and not tasks._rule_fields_allowed(user):
        tasks._deny()


def _people(doc):
    proxy = frappe._dict(
        company=doc.company, patient=doc.patient, encounter_key=handoff.encounter(doc)
    )
    from rehab.doctor_workstation import quiet

    return [
        r
        for r in routing._people(proxy, doc.department)
        if r["value"] != doc.assigned_to
        and quiet(lambda: (_eligible(doc, r["value"]), True)[1], validation=True)
    ]


@business_whitelist(methods=["GET"])
def candidates(name):
    return access.no_store(_people(_lead_task(name)))


@business_whitelist(methods=["GET"])
def department():
    company, dept = routing._lead()
    active = frappe.get_all(
        tasks.TASK,
        filters=dict(
            company=company,
            department=dept,
            assigned_role=THERAPIST,
            status=["in", list(ACTIVE_STATES)],
            docstatus=0,
        ),
        fields=[
            "name",
            "patient",
            "patient_encounter",
            "inpatient_record",
            "modified",
            "company",
            "department",
            "status",
            "assessment_template",
            "due_date",
            "assigned_to",
            "stage",
        ],
        order_by="due_date asc, name",
        limit_page_length=0,
    )
    result = []
    lookup = {r.name: r for r in active}
    pending = {}
    history = {}
    if active:
        for r in entries.rows(
            TRANSFER,
            {
                "state": "Pending",
                "company": company,
                "department": dept,
                "source": ["in", list(lookup)],
            },
            limit=0,
        ):
            if entries.body(r)["version"] == str(lookup[r.source].modified):
                pending.setdefault(r.source, r)
        for r in frappe.db.sql(
            """select target,patient,encounter_key,name,actor,creation,extra_json
                from `tabRehab Patient Operation` where action=%s and target in %s order by creation,name""",
            (EVENT, tuple(lookup)),
            as_dict=True,
        ):
            history.setdefault((r.target, r.patient, r.encounter_key), []).append(r)
    for doc in active:
        doc.doctype = tasks.TASK
        key = handoff.encounter(doc)
        if not key:
            continue
        current = _fold(doc, history.get((doc.name, doc.patient, key), []), pending.get(doc.name))
        result.append(
            dict(
                name=doc.name,
                patient=doc.patient,
                encounter=handoff.encounter(doc)[3:],
                template=doc.assessment_template,
                stage=doc.stage,
                worker=doc.assigned_to,
                status=doc.status,
                due_date=str(doc.due_date or ""),
                version=current["version"],
                transfer=current["transfer"],
                issue=current["issue"]["reason"] if current["issue"] else None,
                consult=bool(current["invite"]),
            )
        )
    waiting = routing.inbox()["rows"]
    return access.no_store(
        dict(
            company=company,
            department=dept,
            rows=result,
            date=nowdate(),
            unassigned=len(waiting),
            late=sum(bool(r.get("due_date")) and str(r["due_date"]) < nowdate() for r in waiting),
        )
    )


@business_whitelist(methods=["GET"])
def inbox():
    user = frappe.session.user
    if not tasks._roles().intersection({THERAPIST, PHYSICIAN}):
        tasks._deny()
    transfers = []
    if THERAPIST in tasks._roles():
        for r in entries.rows(TRANSFER, {"state": "Pending", "principal": user}, limit=0):
            task = frappe.get_doc(tasks.TASK, r.source)
            if (
                not handoff.encounter(task)
                or task.status not in ACTIVE_STATES
                or task.assigned_role != THERAPIST
            ):
                continue
            if entries.body(r)["version"] != str(task.modified):
                continue
            try:
                _eligible(task, user)
            except frappe.PermissionError, frappe.ValidationError:
                continue
            transfers.append(
                dict(
                    name=r.name,
                    task=task.name,
                    patient=task.patient,
                    template=task.assessment_template,
                    sender=entries.body(r)["sender"],
                    reason=entries.body(r)["reason"],
                    due_date=task.due_date,
                    version=state(task)["version"],
                )
            )
    pending = []
    candidates = frappe.db.sql(
        """select distinct t.name from `tabRehab Assessment Task` t
        join `tabRehab Patient Operation` o on t.name=o.target and o.action=%s
        where t.assigned_to=%s and t.status in ('Assigned','In Progress','Completed')""",
        (EVENT, user),
    )
    for (name,) in candidates:
        try:
            task = _worker(name)
        except frappe.PermissionError, frappe.ValidationError:
            continue
        current = state(task)
        if current["invite"] or current["issue"]:
            pending.append(
                dict(
                    name=name,
                    patient=task.patient,
                    template=task.assessment_template,
                    status=task.status,
                    issue=bool(current["issue"]),
                    consult=bool(current["invite"]),
                    due_date=task.due_date,
                )
            )
    return access.no_store(dict(transfers=transfers, pending=pending))


@business_whitelist(methods=["POST"])
@atomic
def transfer(data):
    p = access.payload(data, {"name", "action", "version", "receiver", "note", "request_id"})
    actor_lock()
    op = p.get("action")
    if op in ("offer", "cancel"):
        task = _lead_task(p.get("name"), True)
    elif op in ("accept", "decline"):
        entry = entries.find(access.text(p.get("name")), TRANSFER)
        if not entry or entry.principal != frappe.session.user:
            tasks._deny()
        task = frappe.get_doc(tasks.TASK, entry.source, for_update=True)
        if task.assigned_role != THERAPIST or task.status not in ACTIVE_STATES or task.docstatus:
            tasks._deny()
    else:
        tasks._deny()
    rid = request_key(EVENT, p.get("request_id"))
    if any(r.request_id == rid and r.request_digest == digest(p) for r in _log(task, True)):
        return access.no_store(dict(name=task.name, action=op))
    current = _check_version(task, p)
    if op == "offer":
        from rehab.assessment_self import guard_edit
        guard_edit(task)
        from rehab.assessment_capture import guard_edit as guard_capture
        guard_capture(task)
        receiver = access.text(p.get("receiver"))
        if current["transfer"] or receiver not in {r["value"] for r in _people(task)}:
            tasks._deny("已有待接收交接或接收人不在本科室授权范围。")
        reason = _note(p.get("note"), "改派原因")
        key = entries.key(
            "assessment-transfer",
            task.name,
            str(task.modified),
            receiver,
            request_key(EVENT, p.get("request_id")),
        )
        entries.save(
            TRANSFER,
            key,
            principal=receiver,
            company=task.company,
            department=task.department,
            source=task.name,
            state="Pending",
            data=dict(
                sender=frappe.session.user,
                reason=reason,
                patient=task.patient,
                version=str(task.modified),
                due=str(task.due_date),
                **{"from": task.assigned_to},
            ),
        )
        _record(task, dict(action=op, note=reason, recipient=receiver), p)
    else:
        name = current["transfer"]
        if not name or (op != "cancel" and name != p["name"]):
            tasks._deny()
        stored = entries.find(name, TRANSFER, True)
        if stored.state != "Pending" or stored.source != task.name:
            tasks._deny()
        if op == "accept":
            if frappe.session.user not in {r["value"] for r in _people(task)}:
                tasks._deny("接收人已不在原科室授权范围内，请退回改派。")
            handoff.accept_transfer(name, str(task.modified))
            reason = "已确认接收"
        else:
            reason = _note(p.get("note"), "撤回或退回说明")
            entries.save(
                TRANSFER,
                name,
                principal=stored.principal,
                company=task.company,
                department=task.department,
                source=task.name,
                state="Superseded",
                data=entries.body(stored),
            )
        _record(task, dict(action=op, note=reason, source=name), p)
    return access.no_store(dict(name=task.name, action=op))
