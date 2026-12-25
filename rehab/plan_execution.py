"""Plan provenance for the physician workstation. Native orders keep their own lifecycle."""

import json
from uuid import NAMESPACE_URL, uuid5

import frappe
from frappe.utils import getdate

from rehab import charge_access as access, clinical_v8_api as clinical, clinical_v8_store as store
from rehab import (
    clinical_v8_plans as plans,
    doctor_pathway as pathway,
    doctor_workstation as station,
    interim_rules,
)
from rehab import patient_course_console as course, plan_link_rules as rules
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, version
from rehab.screening_api import atomic

LINK = "Plan Order Linked"
CONTINUED = "Interim Continued"


def _links(doc, lock=False):
    rows = frappe.db.sql(
        """select note from `tabRehab Clinical Workspace Event`
        where record=%s and action=%s order by creation,name"""
        + (" for update" if lock else ""),
        (doc.name, LINK),
    )
    links = [json.loads(r[0]) for r in rows]
    for i, line in enumerate(json.loads(doc.content_json)["items"], 1):
        if line.get("reuse_order"):
            links.append(dict(line=i, order=line["reuse_order"]))
    return links


def opening_reference(order, key, item):
    """Only expose plans whose source AND immutable order-link event agree."""
    ref = item.get("plan_ref")
    if not isinstance(ref, dict) or type(ref.get("line")) is not int or not ref.get("plan"):
        return None
    try:
        plan = store.read(ref["plan"], kind="Plan")
    except frappe.DoesNotExistError:
        return None
    if (
        plan.patient != order.patient
        or plan.company != order.company
        or plan.encounter_key != key
        or not plan.patient_episode
        or plan.patient_episode != ref.get("episode")
        or plan.status not in {"Effective", "Suspended", "Completed", "Exited", "Superseded"}
        or item.get("therapy_type") != order.therapy_type
        or {"line": ref["line"], "order": order.name} not in _links(plan)
    ):
        return None
    content = json.loads(plan.content_json)
    for evaluation in content.get("evaluations") or []:
        source = evaluation.get("pathway_assessment") if isinstance(evaluation, dict) else None
        if source:
            store.evidence(
                dict(doctype="Rehab Assessment Task", name=source["name"]),
                order.patient,
                key,
                False,
            )
    return dict(
        name=plan.name,
        title=content["title"],
        episode=plan.patient_episode,
        revision=plan.revision,
        line=ref["line"],
        status=plan.status,
    )


def _visible_order(doc, name):
    order, row, key = station.read_record(name, "Rehab Order")
    if (order.patient, order.company, key) != (doc.patient, doc.company, doc.encounter_key):
        store.deny()
    return dict(name=order.name, status=order.status, stop_state=row.get("stop_state"))


def _report(plan, assessment, lock=False):
    from rehab import interim_review, patient_outcome_console

    station.clinician()
    if not station.identities(plan.company):
        store.deny()
    process = patient_outcome_console.course(plan.patient, plan.encounter_key, plan.patient_episode)
    task = interim_review.check_source(access.text(assessment), process, lock=lock)
    if task.stage != "Interim" or (task.patient, task.company) != (plan.patient, plan.company):
        store.deny()
    ref = store.evidence(
        dict(doctype="Rehab Assessment Task", name=task.name), plan.patient, plan.encounter_key
    )
    body = json.loads(plan.content_json)
    day = str(task.assessed_at)[:10]
    if not body["starts_on"] <= day <= body["ends_on"]:
        access.fail("本次中评日期不在该方案治疗周期内，请核对方案。")
    return ref


def _decision(plan, event):
    saved = json.loads(frappe.db.get_value(store.EVENT, event.name, "snapshot_json")).get("interim")
    if not saved:
        return {}
    ref = saved["report"]
    if _report(plan, ref["name"]) != ref:
        return None
    return dict(assessment=ref["name"], note=saved["note"], next_review=saved.get("next_review"))


def annotate(doc, result):
    for link in _links(doc):
        order = pathway.visible(lambda: _visible_order(doc, link["order"]))
        item = result["content"]["items"][link["line"] - 1]
        item["linked"] = order or {"restricted": True}
    result["history"] = []
    for event in frappe.get_all(
        store.EVENT,
        filters={"record": doc.name},
        fields=["name", "actor", "creation", "note", "action"],
        order_by="creation desc, name desc",
        limit_page_length=0,
    ):
        detail = {}
        if event.action == CONTINUED or (event.action == "Plan Paused" and not event.note):
            detail = pathway.visible(lambda: _decision(doc, event))
            if detail is None:
                detail = dict(restricted=True)
        entry = dict(
            actor=event.actor,
            at=str(event.creation),
            action=event.action,
            note=event.note
            if event.action
            in {
                "Review Approved",
                "Review Returned",
                "Plan Paused",
                "Plan Resumed",
                "Plan Terminated",
                "Plan Completed",
                "Superseded",
                "Submitted",
            }
            else "",
        )
        entry.update(detail)
        result["history"].append(entry)


def source(item, patient, key, company, complete, lock):
    ref = access.payload(item["plan_ref"], {"plan", "episode", "modified", "line"})
    plan = store.read(access.text(ref.get("plan")), lock=lock, kind="Plan")
    if (plan.patient, plan.company, plan.encounter_key, plan.patient_episode) != (
        patient,
        company,
        key,
        ref.get("episode"),
    ) or not plan.patient_episode:
        store.deny()
    version(plan, ref.get("modified"))
    if plan.status != "Effective":
        frappe.throw("仅可从当前生效的治疗方案开立医嘱。")
    visit = store.context(patient, key, plan.patient_episode, active=True)
    content = json.loads(plan.content_json)
    line = store.rule(rules.order_line, content, ref, item, complete)
    if complete:
        if getdate(item["end_date"]) < getdate():
            frappe.throw("项目有效期已过，请核对方案日期。")
        if any(r["line"] == ref["line"] for r in _links(plan, lock)):
            frappe.throw("此方案项目已有医嘱，请查看原医嘱或修订方案。")
        plans.validate_saved_plan(plan, patient, key, plan.patient_episode)
        for evaluation in content.get("evaluations") or []:
            evidence = (
                evaluation.get("pathway_assessment") if isinstance(evaluation, dict) else None
            )
            if evidence:
                store.evidence(evidence, patient, key)
        team = access.checked("Rehab Therapy Team", line["team"], lock=lock)
        if (
            not team.enabled
            or team.company != company
            or team.department != visit.medical_department
        ):
            frappe.throw("原责任团队已停用或不属于本次就诊的机构和科室。")
    return plan


def link_order(item, order, request):
    ref = item["plan_ref"]
    plan = store.read(ref["plan"], lock=True, kind="Plan")
    linked = frappe.db.sql(
        """select name,episode,status from `tabRehab Patient Episode Link`
        where section='orders' and source_name=%s and status in ('Active','Pending') for update""",
        (order,),
        as_dict=True,
    )
    if linked:
        if (
            len(linked) != 1
            or linked[0].episode != plan.patient_episode
            or linked[0].status != "Active"
        ):
            frappe.throw("医嘱已关联其他疗程或尚待复核。")
        store.E.read_link(linked[0].name, lock=True)
    else:
        store.E.add_source(
            plan.patient_episode,
            "orders",
            order,
            str(uuid5(NAMESPACE_URL, request + ":plan:" + order)),
            evidence="依据已复核的本疗程治疗方案开立或复用",
            confirmed=True,
        )
    store.log(plan, LINK, json.dumps({"line": ref["line"], "order": order}, ensure_ascii=False))


TRANSITIONS = {
    "continue": ({"Effective"}, "Effective", CONTINUED),
    "pause": ({"Effective"}, "Suspended", "Plan Paused"),
    "resume": ({"Suspended"}, "Effective", "Plan Resumed"),
    "terminate": ({"Effective", "Suspended"}, "Exited", "Plan Terminated"),
    "complete": ({"Effective"}, "Completed", "Plan Completed"),
}


def _owned(patient, key, episode, name, lock=False):
    visit = course._visit(patient, key, write=True)
    if lock:
        course._active_episode(patient, key, episode)
    store.context(patient, key, episode, active=True)
    plan = pathway._record(visit, key, episode, name, "Plan", lock)
    if plan.author != frappe.session.user or not pathway._outline(plan):
        store.deny()
    return plan


def linked_orders(plan):
    orders = []
    for link in _links(plan):
        item = pathway.visible(lambda: _visible_order(plan, link["order"]))
        if not item:
            orders.append(dict(restricted=True))
            continue
        trace = pathway.visible(
            lambda: pathway.tracking(plan.patient, plan.encounter_key, item["name"])
        )
        tasks = trace.get("tasks") if trace else None
        if tasks is None and trace and trace.get("summary"):
            summary = trace["summary"]
            item["summary"] = {key: summary[key] for key in
                               ("progress", "booked", "submitted", "overdue", "next_start") if key in summary}
        item["tasks"] = (
            None
            if tasks is None
            else [{k: t[k] for k in ("name", "starts", "ends", "status")} for t in tasks]
        )
        orders.append(item)
    return orders


def _continuation(plan, report, next_review, lock):
    from rehab import patient_outcome_console

    process = patient_outcome_console.course(plan.patient, plan.encounter_key, plan.patient_episode)
    day = store.rule(
        interim_rules.continued_review, next_review, str(getdate()), json.loads(plan.content_json), process
    )
    rows = frappe.db.sql(
        """select snapshot_json from `tabRehab Clinical Workspace Event`
           where record=%s and action=%s order by creation desc, name desc"""
        + (" for update" if lock else ""),
        (plan.name, CONTINUED),
    )
    if any(json.loads(row[0])["interim"]["report"]["name"] == report["name"] for row in rows):
        access.fail("该方案已记录本次中评的继续决定，请刷新查看。")
    return day


def _image(plan, action, assessment=None, *, next_review=None, lock=False):
    if action not in TRANSITIONS or plan.status not in TRANSITIONS[action][0]:
        frappe.throw("方案状态已变化，请刷新后重新核对。")
    if action == "continue" and not assessment:
        access.fail("请选择本疗程已完成的中期评估。")
    if assessment is not None and action not in ("continue", "pause"):
        store.deny()
    if next_review is not None and action != "continue":
        store.deny()
    if action in ("terminate", "complete", "continue") and frappe.db.exists(
        store.RECORD,
        {
            "kind": "Plan",
            "previous_record": plan.name,
            "status": ["in", ["Draft", "Returned", "Pending Review", "Effective"]],
        },
    ):
        frappe.throw("该方案已有后续版本，请先处理调整版本。")
    if action == "resume":
        if getdate(json.loads(plan.content_json)["ends_on"]) < getdate():
            frappe.throw("已超过治疗周期，请重新制定方案。")
        plans.validate_saved_plan(plan, plan.patient, plan.encounter_key, plan.patient_episode)
    report = _report(plan, assessment, lock) if assessment is not None else None
    if action == "continue":
        next_review = _continuation(plan, report, next_review, lock)
    orders = linked_orders(plan)
    parts = [frappe.session.user, plan.name, str(plan.modified), plan.status, action, orders]
    if report:
        # Continuing a plan deliberately does not change its modified timestamp.
        # Invalidate other open decision dialogs when a new opinion is recorded.
        last = frappe.db.sql(
            """select name from `tabRehab Clinical Workspace Event`
               where record=%s and action=%s order by creation desc, name desc limit 1"""
            + (" for update" if lock else ""),
            (plan.name, CONTINUED),
        )
        parts.extend([report, str(getdate()), last[0][0] if last else None])
    return dict(orders=orders, token=digest(parts), report=report, next_review=next_review)


@business_whitelist(methods=["GET"])
def preview(patient, key, episode, name, modified, action, assessment=None):
    plan = _owned(patient, key, episode, name)
    version(plan, modified)
    image = _image(plan, action, assessment)
    return access.no_store(dict(orders=image["orders"], token=image["token"]))


@business_whitelist(methods=["POST"])
@atomic
def transition(data):
    fields = access.payload(
        data,
        {
            "patient",
            "key",
            "episode",
            "name",
            "modified",
            "action",
            "note",
            "token",
            "request",
            "confirmed",
            "assessment",
            "next_review",
        },
    )
    actor_lock()
    plan = _owned(fields["patient"], fields["key"], fields["episode"], fields["name"], True)
    request = store.rule(clinical.request_id, fields.get("request"))
    signature = digest(["plan_state", fields])
    old = frappe.db.get_value(
        store.OP,
        dict(actor=frappe.session.user, request_id=request),
        ["name", "request_digest"],
        as_dict=True,
    )
    if old:
        if old.request_digest != signature:
            frappe.throw("相同请求编号不能用于其他操作。")
        return access.no_store(clinical.receipt_for(frappe.get_doc(store.OP, old.name)))
    version(plan, fields.get("modified"))
    action = access.text(fields.get("action"))
    image = _image(
        plan, action, fields.get("assessment"), next_review=fields.get("next_review"), lock=True
    )
    if fields.get("confirmed") is not True or image["token"] != fields.get("token"):
        frappe.throw("复评决定、关联医嘱、预约或方案已发生变化，请重新核对。")
    note = store.rule(store.text, fields.get("note"), "办理依据", True, 1000)
    _, plan.status, event = TRANSITIONS[action]
    refs = store.refs_for(plan)
    if image["report"]:
        detail = dict(report=image["report"], note=note, next_review=image["next_review"])
        refs.append(dict(kind="assessment", name=image["report"]["name"]))
        if action == "continue":
            # The approved version, dates, existing orders and appointments stay untouched.
            store.log(plan, event, interim=detail)
        else:
            store.save(plan, event, interim=detail)
    else:
        store.save(plan, event, note)
    result = dict(name=plan.name, status=plan.status, modified=str(plan.modified))
    return access.no_store(
        clinical.record_receipt(
            "plan_state",
            request,
            signature,
            result,
            refs,
            dict(patient=plan.patient, encounter=plan.encounter_key),
        )
    )
