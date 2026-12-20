"""Patient-origin answers are private until sent. Only a clinician can adopt a draft."""

import json

import frappe
from frappe.utils import getdate, nowdate
from rehab import (
    assessment_api as tasks,
    assessment_coordination as team,
    assessment_workbench_api as bench,
)
from rehab import charge_access as access, intake_hub, patient_portal_api as portal
from rehab import assessment_profile_sources as profiles
from rehab.assessment_context import require_initial_date
from rehab.assessment_profile_rules import frozen_snapshot, PROFILE, NATIVE_FIELD
from rehab.assessment_rules import digest, snapshot_from_task, validate_note
from rehab.assessment_runtime import task_context
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, request_key
from rehab.screening_api import atomic
from rehab.self_report_rules import answer_sheet
from rehab.workbench_v15_tasks import encounter, active_visit

EVENT = "assessment_self_report"
OPEN = {"invite", "draft", "return", "submitted"}
NOTICE = "我确认由本人填写，同意医院保存本次作答并在提交后交由负责本次评估的医护人员核对。每次选择都会保存草稿，提交前可修改或稍后继续，提交后如需修改请联系医护人员。自评不会自动生成正式评估结论。"


def _latest(task, lock=False):
    rows = frappe.db.sql(
        """select name,actor,creation,extra_json,request_id,request_digest from `tabRehab Patient Operation`
       where action=%s and target=%s and patient=%s and encounter_key=%s order by creation desc,name desc limit 1"""
        + (" for update" if lock else ""),
        (EVENT, task.name, task.patient, encounter(task)),
        as_dict=True,
    )
    if not rows:
        return {}
    row = rows[0]
    return dict(
        json.loads(row.extra_json),
        event=row.name,
        time=str(row.creation),
        actor=row.actor,
        request=row.request_id,
        stamp=row.request_digest,
    )


def _append(task, p, entry):
    return intake_hub.append(
        EVENT,
        task.name,
        request_key(EVENT, p["request_id"]),
        entry,
        person=task.patient,
        encounter=encounter(task),
        stamp=digest(p),
    )


def _version(task, state):
    return digest([task.name, str(task.modified), state.get("event"), task.template_digest])


def _repeat(p, state):
    request = request_key(EVENT, p.get("request_id"))
    if state.get("request") == request:
        if digest(p) != state["stamp"]:
            frappe.throw("同一请求的内容已变化，请刷新。")
        return True
    return False


def _template(task, lock=False):
    snapshot = tasks._rule(frozen_snapshot, snapshot_from_task(task))
    scoring = snapshot.get("scoring_profile")
    if (
        not scoring
        or not scoring["content"].get("self_report")
        or digest(snapshot) != task.template_digest
    ):
        frappe.throw("本任务未使用审核通过的患者自评版本。")
    info = frappe.db.get_value(
        PROFILE,
        scoring["definition"],
        ["template", "status", "version", "content_digest"],
        as_dict=True,
        for_update=lock,
    )
    raw = frappe.db.get_value(
        profiles.TEMPLATE, task.assessment_template, NATIVE_FIELD, for_update=lock
    )
    if (
        not info
        or info.status != "Published"
        or info.template != task.assessment_template
        or info.content_digest != scoring["content_digest"]
        or info.version != scoring["version"]
        or not raw
        or json.loads(raw) != profiles.pointer(scoring)
    ):
        frappe.throw("自评版本已更新或停用，请联系医护人员。")
    return snapshot


def _live(task, state, lock=False):
    if (
        task.status != "Assigned"
        or task.docstatus
        or not encounter(task)
        or any(r.answered for r in task.responses)
    ):
        frappe.throw("本次任务已开始专业填写或已关闭，不可继续自评。")
    if state.get("action") in OPEN and (
        state["worker"] != task.assigned_to
        or state["modified"] != str(task.modified)
        or state["fingerprint"] != task.template_digest
    ):
        frappe.throw("评估任务已变更，请由医护人员撤回并重新核对。")
    active_visit(task)
    if (
        task.patient_encounter
        and task.stage == "Initial"
        and frappe.db.get_value("Patient Encounter", task.patient_encounter, "docstatus")
    ):
        frappe.throw("本次门诊已结束。")
    require_initial_date(task.patient_encounter, task.stage, task.due_date)
    if not task.due_date or getdate(task.due_date) < getdate(nowdate()):
        frappe.throw("已超过本次自评截止日期，请联系医护人员。")
    if not frappe.db.get_value("User", task.assigned_to, "enabled") or not tasks.task_permission(
        task, "write", user=task.assigned_to
    ):
        tasks._deny()
    coordination = team.state(task, lock)
    if coordination["transfer"] or coordination["issue"]:
        frappe.throw("当前任务存在交接或未解除的异常，暂不能办理自评。")
    return _template(task, lock)


def _grant(task, lock=False):
    rows = frappe.get_all(
        "Rehab Patient Access",
        filters=dict(
            patient=task.patient,
            company=task.company,
            status="Active",
            expires_on=[">=", nowdate()],
        ),
        pluck="name",
        limit_page_length=2,
    )
    if len(rows) != 1:
        frappe.throw("未找到唯一生效的本人门户授权，请核对患者账号、所属机构和授权期限。")
    grant = frappe.get_doc("Rehab Patient Access", rows[0], for_update=lock)
    portal.live(grant, True, lock)
    return grant


def guard_edit(task):
    if task.get("scoring_profile_json") and _latest(task, True).get("action") in OPEN:
        frappe.throw("患者自评尚未办结，请先核对并采纳，或撤回本次自评。")


def _eligible(task):
    return bool(
        task.get("scoring_profile_json")
        and json.loads(task.scoring_profile_json).get("content", {}).get("self_report")
    )


def _review(task, current):
    status = current.get("action", "new")
    data = dict(
        status=status,
        version=_version(task, current),
        at=current.get("time"),
        reason=current.get("reason", ""),
    )
    if status in ("submitted", "adopt"):
        snap = tasks._rule(frozen_snapshot, snapshot_from_task(task))
        data["answers"] = [
            dict(
                title=q["parameter"],
                label=q["allowed_scores"][v]["label"] if v is not None else "未作答或已跳过",
            )
            for q, v in zip(snap["parameters"], current["choices"])
        ]
        data["submitted_at"] = current.get("submitted_at") or current["time"]
    return data


def queue_flags(rows):
    """Only project the latest state, never return responses or portal identities."""
    mine = {
        r.name: r for r in rows if r.status == "Assigned" and r.assigned_to == frappe.session.user
    }
    if not mine:
        return
    events = frappe.db.sql(
        """
        select target, patient, state from (
            select o.target, o.patient, JSON_UNQUOTE(JSON_EXTRACT(o.extra_json,'$.action')) as state,
                row_number() over (partition by o.target order by o.creation desc, o.name desc) as rn
            from `tabRehab Patient Operation` o
            join `tabRehab Assessment Task` t on t.name=o.target and t.patient=o.patient
            where o.action=%s and o.target in %s and t.assigned_to=%s and t.assigned_role in %s
        ) latest where rn=1""",
        (EVENT, tuple(mine), frappe.session.user, tuple(tasks._roles()) or ("",)),
    )
    for name, patient, status in events:
        if status in OPEN and mine[name].patient == patient:
            mine[name]["self_status"] = status


def workspace(task):
    if (
        not _eligible(task)
        or task.assigned_to != frappe.session.user
        or task.assigned_role not in tasks._roles()
        or not encounter(task)
    ):
        return None
    current = _latest(task)
    if task.status != "Assigned" and current.get("action") != "adopt":
        return None
    if current.get("action") == "submitted":
        from rehab.doctor_workstation import quiet

        def still_visible():
            _live(task, current)
            return _grant(task).name == current["grant"]

        if not quiet(still_visible, validation=True):
            return dict(status="submitted", version=_version(task, current), unavailable=True)
    return _review(task, current)


@business_whitelist(methods=["POST"])
@atomic
def handle(data):
    p = access.payload(data, {"name", "action", "version", "reason", "request_id", "confirmed"})
    actor_lock()
    name = access.text(p.get("name"))
    bench.access(detail=True, own_task=name)
    task = team._worker(name, True)
    if not _eligible(task) or task.docstatus:
        tasks._deny()
    current = _latest(task, True)
    if _repeat(p, current):
        return access.no_store(_review(task, current))
    if _version(task, current) != p.get("version") or p.get("confirmed") is not True:
        frappe.throw("请刷新任务，核对患者、量表和当前自评状态后确认。")
    action = p.get("action")
    status = current.get("action")
    entry = dict(
        action=action,
        worker=task.assigned_to,
        modified=str(task.modified),
        fingerprint=task.template_digest,
    )
    if action == "invite" and status not in OPEN:
        _live(task, current, True)
        grant = _grant(task, True)
        entry.update(grant=grant.name)
    elif action == "cancel" and status in OPEN:
        entry.update(
            reason=tasks._rule(validate_note, p.get("reason"), "撤回原因", True, 500),
            source=current["event"],
        )
    elif action in ("return", "adopt") and status == "submitted":
        snap = _live(task, current, True)
        grant = _grant(task, True)
        if current["grant"] != grant.name:
            tasks._deny()
        entry.update(
            grant=grant.name,
            source=current["event"],
            invitation=current["invitation"],
            choices=current["choices"],
            submitted_at=current["time"],
        )
        if action == "return":
            entry["reason"] = tasks._rule(validate_note, p.get("reason"), "退回说明", True, 500)
        else:
            _, answers = tasks._rule(
                answer_sheet, snap, current["choices"], task_context(task, snap), submit=True
            )
    else:
        frappe.throw("当前状态不允许此操作。")
    _append(task, p, entry)
    if action == "adopt":
        tasks._save_result(
            name,
            answers,
            task.conclusion or "",
            task.recommendations or "",
            str(task.modified),
            False,
            task.assessed_at,
        )
    return access.no_store(_review(task, _latest(task, True)))


def _binding(invite, lock=False):
    if not portal.portal_account():
        portal.deny()
    invite = access.text(invite)
    first = frappe.db.get_value(
        "Rehab Patient Operation",
        dict(name=invite, action=EVENT),
        ["target", "extra_json", "patient", "encounter_key"],
        as_dict=True,
    )
    start = json.loads(first.extra_json) if first else {}
    if start.get("action") != "invite" or not frappe.db.exists(
        portal.ACCESS, {"name": start["grant"], "portal_user": frappe.session.user}
    ):
        portal.deny()
    task = frappe.get_doc(tasks.TASK, first.target, for_update=lock)
    grant, person = portal.own(start["grant"], True, lock)
    current = _latest(task, lock)
    if (
        current.get("action") not in OPEN
        or current.get("invitation", current.get("event")) != invite
        or current.get("grant") != grant.name
        or (task.patient, task.company) != (grant.patient, grant.company)
        or (first.patient, first.encounter_key) != (task.patient, encounter(task))
    ):
        portal.deny()
    snap = _live(task, current, lock)
    return task, snap, current, grant, person


def _patient_form(invite, binding):
    task, snap, current, grant, person = binding
    out = dict(
        invitation=invite,
        patient_name=person.patient_name,
        company=grant.company,
        stage=task.stage,
        title=snap["template"],
        due=str(task.due_date),
        status=current["action"],
        version=_version(task, current),
        notice=NOTICE,
        reason=current.get("reason", ""),
        saved=current.get("time"),
    )
    if current["action"] != "submitted":
        sheet, _ = tasks._rule(
            answer_sheet,
            snap,
            current.get("choices", [None] * len(snap["parameters"])),
            task_context(task, snap),
        )
        out.update(sheet)
    return out


@business_whitelist(methods=["GET"])
def patient_home():
    if not portal.portal_account():
        portal.deny()
    from frappe.sessions import get_csrf_token

    # Verifying the grant uses frappe.set_user, which clears session.data.
    token = get_csrf_token()
    names = frappe.db.sql(
        """select o.name from `tabRehab Patient Operation` o
        join `tabRehab Patient Access` a on a.patient=o.patient and a.portal_user=%s
        and a.status='Active' and a.expires_on>=%s
        join `tabRehab Assessment Task` t on o.target=t.name and t.company=a.company
        and t.patient=a.patient and t.status='Assigned' and t.docstatus=0
        where o.action=%s and JSON_UNQUOTE(JSON_EXTRACT(o.extra_json,'$.action'))='invite'
        and JSON_UNQUOTE(JSON_EXTRACT(o.extra_json,'$.grant'))=a.name
        order by o.creation desc""",
        (frappe.session.user, nowdate(), EVENT),
    )
    rows = []
    from rehab.doctor_workstation import quiet

    for (name,) in names:
        binding = quiet(lambda: _binding(name), validation=True)
        if binding:
            task, snap, current, grant, person = binding
            rows.append(
                dict(
                    invitation=name,
                    title=snap["template"],
                    patient_name=person.patient_name,
                    due=str(task.due_date),
                    status=current["action"],
                    company=grant.company,
                    stage=task.stage,
                )
            )
    return access.no_store(dict(rows=rows, csrf_token=token))


@business_whitelist(methods=["GET"])
def patient_form(invitation):
    return access.no_store(_patient_form(invitation, _binding(invitation)))


@business_whitelist(methods=["POST"])
@atomic
def patient_save(data):
    p = access.payload(
        data, {"invitation", "version", "choices", "submit", "confirmed", "request_id", "notice"}
    )
    portal.patient_lock()
    invite = p.get("invitation")
    binding = _binding(invite, True)
    task, snap, current, grant, person = binding
    if _repeat(p, current):
        return access.no_store(_patient_form(invite, binding))
    if (
        current["action"] == "submitted"
        or _version(task, current) != p.get("version")
        or type(p.get("submit")) is not bool
        or p.get("confirmed") is not True
        or p.get("notice") != NOTICE
    ):
        frappe.throw("自评内容或状态已变化，请重新载入并核对。")
    sheet, _ = tasks._rule(
        answer_sheet, snap, p.get("choices"), task_context(task, snap), submit=p["submit"]
    )
    entry = dict(
        action="submitted" if p["submit"] else "draft",
        grant=grant.name,
        invitation=invite,
        notice=NOTICE,
        source=current["event"],
        choices=sheet["choices"],
        reason=current.get("reason", ""),
        worker=task.assigned_to,
        modified=str(task.modified),
        fingerprint=task.template_digest,
    )
    _append(task, p, entry)
    return access.no_store(_patient_form(invite, (task, snap, _latest(task, True), grant, person)))
