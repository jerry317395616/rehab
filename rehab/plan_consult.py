"""Asynchronous consultations scoped to a single reviewed rehabilitation plan revision."""

import json

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import (
    assessment_api,
    charge_access as access,
    clinical_v8_api as clinical,
    clinical_v8_store as store,
    doctor_pathway as pathway,
    medical_staff,
    patient_course_console as course,
)
from rehab.assessment_rules import digest
from rehab.clinical_v8_rules import rows, stamp
from rehab.function_access import business_whitelist
from rehab.patient_portal_rules import canonical
from rehab.patient_v7_policy import request_id
from rehab.protocol_api import actor_lock, version
from rehab.screening_api import atomic

OPEN = "In Progress"
LIVE = ("Effective", "Suspended")
MDT = dict(kind="MDT", source_doctype=store.RECORD)


def _profession(user, company):
    roles = store.V.live_roles(user)
    if "Rehab Physician" in roles and medical_staff.doctor_account(user, company):
        return "医师"
    if "Rehab Therapist" in roles and medical_staff.therapist_available(user, company):
        return "治疗师"
    store.deny("会诊需要本机构有效的医师或治疗师身份。")


def _reports(plan):
    value = json.loads(plan.content_json)
    return {
        ref["pathway_assessment"]["name"]
        for ref in value.get("evaluations") or []
        if isinstance(ref, dict) and ref.get("pathway_assessment")
    }


def check_reader(meeting, value):
    """Also enforced by the shared record reader for legacy queues, events and receipts."""
    user = frappe.session.user
    party = next((p for p in value["participants"] if p["user"] == user), None)
    if not party or _profession(user, meeting.company) != party["role"]:
        store.deny("仅本次受邀且仍在岗的人员可查阅方案会诊。")
    plan = frappe.get_doc(store.RECORD, meeting.source_name)
    if plan.kind != "Plan" or (
        plan.patient,
        plan.company,
        plan.encounter_key,
        plan.patient_episode,
    ) != (meeting.patient, meeting.company, meeting.encounter_key, meeting.patient_episode):
        store.deny()
    for report in _reports(plan):
        store.evidence(
            dict(doctype=assessment_api.TASK, name=report), plan.patient, plan.encounter_key, False
        )


def _eligible(user, plan):
    store.staff(user, plan.patient, plan.encounter_key, plan.company)
    role = _profession(user, plan.company)
    value = json.loads(plan.content_json)
    reports = _reports(plan)
    for goal in value.get("goals", []):
        baseline = json.loads(store.read(goal, kind="Goal").content_json).get("baseline")
        if baseline:
            reports.add(baseline)
    for name in reports:
        task = assessment_api._read_task(name)
        if not assessment_api.task_permission(task, "read", user=user) or not frappe.has_permission(
            assessment_api.TASK, "read", doc=task, user=user
        ):
            store.deny()
    for item in value.get("items", []):
        if item.get("reuse_order") and not store._visible_link(
            "Rehab Order", item["reuse_order"], user
        ):
            store.deny()
    return role


def _host(plan):
    if plan.author != frappe.session.user or _profession(plan.author, plan.company) != "医师":
        store.deny("仅原方案医师可主持本次会诊。")
    course._visit(plan.patient, plan.encounter_key, write=True)


def _plan(patient, key, episode, plan, modified, lock=False):
    if not episode:
        store.deny()
    visit = store.context(patient, key, episode, active=True)
    doc = pathway._record(visit, key, episode, plan, "Plan", lock=lock)
    _host(doc)
    version(doc, modified)
    if doc.status not in LIVE:
        frappe.throw("请选择已生效或已暂停的方案。")
    for report in _reports(doc):
        store.evidence(dict(doctype=assessment_api.TASK, name=report), patient, key, False)
    return doc


@business_whitelist(methods=["GET"])
def candidates(patient, key, episode, plan, modified, keyword=""):
    doc = _plan(patient, key, episode, plan, modified)
    result = []
    for item in clinical._directory_rows(doc.company, keyword):
        user = item["value"]
        if user != frappe.session.user and set(item["roles"]) & {
            "Rehab Physician",
            "Rehab Therapist",
        }:
            role = pathway.visible(lambda: _eligible(user, doc))
            if role:
                result.append(dict(value=user, label=item["label"], role=role))
            if len(result) == 30:
                break
    return access.no_store(dict(items=result, now=str(now_datetime())))


def _summary(doc):
    value = json.loads(doc.content_json)
    names = value.get("opinions", {})
    return dict(
        name=doc.name,
        modified=str(doc.modified),
        title=doc.title,
        status=doc.status,
        patient=doc.patient,
        patient_name=store.V.P.patient_doc(doc.patient).patient_name,
        company=doc.company,
        key=doc.encounter_key,
        episode=doc.patient_episode,
        plan=doc.source_name,
        plan_title=value["plan_title"],
        revision=value["revision"],
        host=value["participants"][0]["label"],
        own=doc.author == frappe.session.user,
        confirmed=frappe.session.user in names,
        count=len(names),
        total=len(value["participants"]),
        due_at=value["due_at"],
        overdue=doc.status == OPEN and now_datetime() > get_datetime(value["due_at"]),
    )


def _meeting(name, lock=False):
    doc = store.read(name, lock=lock, kind="MDT")
    if doc.source_doctype != store.RECORD:
        store.deny()
    return doc


@business_whitelist(methods=["GET"])
def inbox(plan="", offset=0):
    store.access()
    # Narrow the scan to this account before checking each source independently.
    filters = dict(
        **MDT, content_json=["like", store.V.P.literal('"user":' + canonical(frappe.session.user))]
    )
    if plan:
        filters["source_name"] = store.V.ident(plan)
    start = frappe.utils.cint(offset)
    if start < 0:
        store.deny()
    names = frappe.get_all(
        store.RECORD,
        filters=filters,
        pluck="name",
        order_by="modified desc, name desc",
        limit_start=start,
        limit_page_length=21,
    )
    items = []
    for name in names[:20]:
        item = pathway.visible(lambda: _summary(_meeting(name)))
        if item:
            items.append(item)
    return access.no_store(dict(items=items, more=len(names) > 20))


def _current(plan, value):
    return plan.status in LIVE and str(plan.modified) == value["plan_modified"]


@business_whitelist(methods=["GET"])
def detail(name):
    doc = _meeting(name)
    value = json.loads(doc.content_json)
    plan = store.read(doc.source_name, kind="Plan")
    content = json.loads(plan.content_json)
    parties = []
    for seat, party in enumerate(value["participants"], 1):
        last = value.get("opinions", {}).get(party["user"])
        record = frappe.get_doc(store.RECORD, last) if last else None
        if record and (
            record.kind != "MDTOpinion"
            or record.source_name != doc.name
            or record.author != party["user"]
        ):
            store.deny()
        parties.append(
            dict(
                seat=seat,
                label=party["label"],
                role=party["role"],
                discipline=party["discipline"],
                me=party["user"] == frappe.session.user,
                revision=record.revision if record else None,
                opinion=json.loads(record.content_json) if record else None,
            )
        )
    writable = doc.status == OPEN and bool(
        pathway.visible(
            lambda: store.context(doc.patient, doc.encounter_key, doc.patient_episode, active=True)
        )
    )
    current = _current(plan, value)
    return access.no_store(
        dict(
            **_summary(doc),
            participants=parties,
            question=value["question"],
            current=current,
            writable=writable,
            decision=value.get("decision"),
            goals=[
                json.loads(store.read(g, kind="Goal").content_json)["title"]
                for g in content.get("goals", [])
            ],
            items=[
                dict(
                    line=line,
                    **{
                        k: item.get(k) for k in ("therapy_type", "sessions", "purpose", "frequency")
                    },
                )
                for line, item in enumerate(content.get("items", []), 1)
            ],
            starts_on=content.get("starts_on"),
            ends_on=content.get("ends_on"),
            plan_status=plan.status,
        )
    )


def _note(data, key, label, required=True, maximum=2000):
    return store.rule(store.text, data.get(key, ""), label, required, maximum)


def _open(data, plan):
    if frappe.db.exists(store.RECORD, dict(**MDT, source_name=plan.name, status=OPEN)):
        frappe.throw("本版已有进行中的会诊，请打开「我的会诊」继续。")
    due = store.rule(stamp, data.get("due_at"), "反馈期限")
    if due <= now_datetime():
        frappe.throw("反馈期限须晚于当前医院时间。")
    parties = []
    seen = set()
    for person in [
        dict(user=plan.author, discipline="方案主持医师"),
        *store.rule(rows, data.get("members"), "会诊成员", 10),
    ]:
        user = store.V.ident(person.get("user"))
        if frappe.db.get_value("User", user, "name") != user:
            store.deny()
        if user in seen:
            frappe.throw("请勿重复邀请成员或邀请本人。")
        seen.add(user)
        role = "医师" if user == plan.author else _eligible(user, plan)
        parties.append(
            dict(
                user=user,
                role=role,
                label=frappe.db.get_value("User", user, "full_name") or user,
                discipline=_note(person, "discipline", "协作方向", maximum=60),
            )
        )
    value = dict(
        plan_modified=str(plan.modified),
        revision=plan.revision,
        plan_title=json.loads(plan.content_json)["title"],
        participants=parties,
        question=_note(data, "question", "讨论问题"),
        due_at=str(due),
        opinions={},
    )
    return store.create(
        "MDT",
        _note(data, "title", "会诊主题", maximum=100),
        value,
        plan.company,
        plan.patient,
        plan.encounter_key,
        plan.patient_episode,
        store.RECORD,
        plan.name,
        responsible=plan.author,
        status=OPEN,
    )


def _act(data, plan):
    doc = _meeting(data.get("name"), lock=True)
    if doc.source_name != plan.name:
        store.deny()
    version(doc, data.get("modified"))
    if doc.status != OPEN:
        frappe.throw("会诊已经结束，不能再次办理。")
    value = json.loads(doc.content_json)
    user = frappe.session.user
    action = data["action"]
    if action != "cancel" and not _current(plan, value):
        frappe.throw("原方案已变更，请主持医师撤销本次会诊并按最新方案重新发起。")
    if action == "opinion":
        record = store.create(
            "MDTOpinion",
            "本人专业意见",
            dict(
                opinion=_note(data, "opinion", "专业意见"),
                disagreement=_note(data, "disagreement", "分歧", False),
                confirmed_at=str(now_datetime()),
            ),
            doc.company,
            doc.patient,
            doc.encounter_key,
            doc.patient_episode,
            store.RECORD,
            doc.name,
            previous=value["opinions"].get(user),
            status="Effective",
        )
        value["opinions"][user] = record.name
    else:
        _host(plan)
        if doc.author != user:
            store.deny()
        if action == "conclude":
            if any(p["user"] not in value["opinions"] for p in value["participants"]):
                frappe.throw("尚有成员未确认本人意见，不能形成结论。")
            result = data.get("result")
            if result not in ("maintain", "revise", "reassess"):
                frappe.throw("请选择会诊建议。")
            for person in value["participants"][1:]:
                if _eligible(person["user"], plan) != person["role"]:
                    store.deny()
            disputed = any(
                json.loads(frappe.get_doc(store.RECORD, n).content_json)["disagreement"]
                for n in value["opinions"].values()
            )
            value["decision"] = dict(
                result=result,
                note=_note(data, "note", "会诊结论"),
                resolution=_note(data, "resolution", "分歧处理", disputed),
                at=str(now_datetime()),
            )
            doc.status = "Completed"
        else:
            value["decision"] = dict(
                result="cancel", note=_note(data, "note", "撤销原因"), at=str(now_datetime())
            )
            doc.status = "Cancelled"
    doc.content_json = canonical(value)
    doc.content_digest = digest(value)
    store.save(doc, "Consult " + action)
    return doc


@business_whitelist(methods=["POST"])
@atomic
def change(data):
    store.access()
    data = access.payload(
        data,
        {
            "action",
            "request",
            "patient",
            "key",
            "episode",
            "plan",
            "name",
            "modified",
            "title",
            "members",
            "question",
            "due_at",
            "opinion",
            "disagreement",
            "note",
            "resolution",
            "result",
            "confirmed",
        },
    )
    request = store.rule(request_id, data.get("request"))
    action = data.get("action")
    if action not in ("open", "opinion", "conclude", "cancel") or data.get("confirmed") is not True:
        frappe.throw("请核对本次会诊资料并确认。")
    actor_lock()
    expected = digest(["plan_consult", data])
    prior = frappe.db.get_value(
        store.OP,
        dict(actor=frappe.session.user, request_id=request),
        ["name", "request_digest"],
        as_dict=True,
    )
    if prior:
        if prior.request_digest != expected:
            frappe.throw("同一请求号不能提交不同内容。")
        return access.no_store(clinical.receipt_for(frappe.get_doc(store.OP, prior.name)))
    patient, key, episode = data.get("patient"), data.get("key"), data.get("episode")
    if not episode:
        store.deny()
    course._active_episode(patient, key, episode)
    if action == "open":
        plan = _plan(patient, key, episode, data.get("plan"), data.get("modified"), lock=True)
        doc = _open(data, plan)
    else:
        visit = store.context(patient, key, episode, active=True)
        plan = pathway._record(visit, key, episode, data.get("plan"), "Plan", lock=True)
        doc = _act(data, plan)
    return access.no_store(
        clinical.record_receipt(
            "plan_consult_" + action,
            request,
            expected,
            dict(name=doc.name, modified=str(doc.modified), status=doc.status),
            store.refs_for(doc),
            dict(patient=patient, encounter=key),
        )
    )
