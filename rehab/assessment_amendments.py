"""Version history and second-person approval for attending-authored initial reports."""

import json

import frappe
from rehab import assessment_api as tasks, charge_access as access, clinical_v8_api as clinical
from rehab import (
    clinical_v8_store as store,
    doctor_pathway as pathway,
    initial_assessment as initial,
)
from rehab import doctor_workstation as station, intake_hub as ledger
from rehab.assessment_rules import validate_note
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, request_key
from rehab.screening_api import atomic

PROPOSE = "initial_report_proposal"
DECIDE = "initial_report_decision"


def _permitted(user, owner, visit, key, rows):
    if user == owner or not pathway._review_role(user, visit.company):
        return False
    store.staff(user, visit.patient, key, visit.company, professional=True)
    for r in rows:
        task = tasks._read_task(r["name"])
        if not tasks.task_permission(task, "read", user=user) or not frappe.has_permission(
            tasks.TASK, "read", doc=task, user=user
        ):
            return False
    return True


def _pending(number, lock=False):
    return frappe.db.sql(
        """select p.name,p.actor,p.extra_json,p.creation from `tabRehab Patient Operation` p
          where p.action=%s and p.target=%s and not exists
          (select 1 from `tabRehab Patient Operation` d where d.action=%s and d.target=p.name)"""
        + (" for update" if lock else ""),
        (PROPOSE, number, DECIDE),
        as_dict=True,
    )


@business_whitelist(methods=["GET"])
def history(key, patient):
    doc = initial._visit(key, patient, False)
    state, target, stamp, _ = initial._snapshot(doc, key)
    found = frappe.db.sql(
        """select name,actor,creation,extra_json from `tabRehab Patient Operation`
        where patient=%s and encounter_key=%s and action=%s and target=%s order by creation desc,name desc""",
        (patient, key, initial.ACTION, target),
        as_dict=True,
    )
    available = {r["name"] for r in state["rows"]}
    versions = []
    for r in found:
        v = json.loads(r.extra_json)
        if not v.get("sources") or not set(v["sources"]) <= available:
            continue
        versions.append(
            dict(
                number=r.name,
                at=str(r.creation),
                actor=r.actor,
                confirmed=v["confirmed"],
                stale=v["stamp"] != stamp,
                report=v["report"],
                reason=v.get("reason"),
                previous=v.get("previous"),
                opinion=v.get("opinion"),
            )
        )
    proposals = frappe.db.sql(
        """select p.name,p.target,p.creation,p.extra_json,d.extra_json as decision
        from `tabRehab Patient Operation` p left join `tabRehab Patient Operation` d on d.target=p.name and d.action=%s
        where p.action=%s and p.actor=%s and p.patient=%s and p.encounter_key=%s order by p.creation desc""",
        (DECIDE, PROPOSE, frappe.session.user, patient, key),
        as_dict=True,
    )
    requests = []
    for r in proposals:
        if r.target not in {v["number"] for v in versions}:
            continue
        p = json.loads(r.extra_json)
        requests.append(
            dict(
                name=r.name,
                number=r.target,
                at=str(r.creation),
                reason=p["reason"],
                reviewer=p["reviewer"],
                decision=json.loads(r.decision) if r.decision else None,
                current=state["number"] == r.target,
                proposed=p["report"],
            )
        )
    return access.no_store(dict(versions=versions, requests=requests))


@business_whitelist(methods=["GET"])
def reviewers(key, patient, keyword=""):
    doc = initial._visit(key, patient, True)
    state = initial._snapshot(doc, key)[0]
    if not state["confirmed"] or state["checks"]:
        access.fail("请先完成评定并处理待办。")
    result = []
    for p in clinical._directory_rows(doc.company, keyword):
        if "Rehab Clinical Reviewer" in p["roles"] and pathway.visible(
            lambda: _permitted(p["value"], frappe.session.user, doc, key, state["rows"])
        ):
            result.append(dict(value=p["value"], label=p["label"]))
            if len(result) == 30:
                break
    return access.no_store(result)


@business_whitelist(methods=["POST"])
@atomic
def propose(data):
    p = access.payload(
        data, {"patient", "key", "version", "report", "reviewer", "reason", "request_id"}
    )
    actor_lock()
    key = p.get("key")
    visit = initial._visit(key, p.get("patient"), True)
    state = initial._snapshot(visit, key, True)[0]
    if not state["confirmed"] or state["checks"] or state["version"] != p.get("version"):
        access.fail("报告已变化，请重新核对。")
    if _pending(state["number"], True):
        access.fail("已有待审核的更正申请，请查看版本记录。")
    reviewer = access.text(p.get("reviewer"))
    if not _permitted(reviewer, frappe.session.user, visit, key, state["rows"]):
        tasks._deny()
    reason = tasks._rule(validate_note, p.get("reason"), "更正原因", True, 1000)
    proposed = initial._content(p.get("report"), state["rows"], True)
    if proposed == state["report"]:
        access.fail("请先修改需要更正的内容。")
    assigned = visit.practitioner if key.startswith("pe:") else visit.primary_practitioner
    row = ledger.append(
        PROPOSE,
        state["number"],
        request_key(PROPOSE, p.get("request_id")),
        dict(
            version=state["version"],
            reviewer=reviewer,
            report=proposed,
            reason=reason,
            practitioner=assigned,
        ),
        person=visit.patient,
        encounter=key,
    )
    return access.no_store(dict(name=row.name))


def _review(row, lock=False):
    p = json.loads(row.extra_json)
    if p["reviewer"] != frappe.session.user or row.actor == frappe.session.user:
        tasks._deny()
    key = row.encounter_key
    visit = station.source(key, lock=lock)
    assigned = visit.practitioner if key.startswith("pe:") else visit.primary_practitioner
    if (
        visit.patient != row.patient
        or assigned != p["practitioner"]
        or visit.docstatus == 2
        or (key.startswith("pe:") and visit.docstatus != 0)
        or (
            key.startswith("ip:")
            and (
                visit.status not in ("Admitted", "Discharge Scheduled") or visit.discharge_datetime
            )
        )
        or not station.doctor_account(row.actor, visit.company)
        or frappe.db.get_value("Healthcare Practitioner", assigned, "user_id") != row.actor
    ):
        tasks._deny()
    state, target, stamp, _ = initial._snapshot(visit, key, lock, owner=row.actor)
    if (
        state["version"] != p["version"]
        or not state["confirmed"]
        or state["checks"]
        or row.target != state["number"]
        or not _permitted(frappe.session.user, row.actor, visit, key, state["rows"])
        or row.name not in {r.name for r in _pending(row.target, lock)}
    ):
        tasks._deny("报告已变化、申请已处理或未获授权，请刷新。")
    return state, target, stamp, p


@business_whitelist(methods=["GET"])
def inbox():
    station.clinician()
    rows = frappe.db.sql(
        """select p.name,p.target,p.creation,p.extra_json,p.actor,p.patient,p.encounter_key
        from `tabRehab Patient Operation` p where p.action=%s
        and JSON_UNQUOTE(JSON_EXTRACT(p.extra_json,'$.reviewer'))=%s and not exists
        (select 1 from `tabRehab Patient Operation` d where d.action=%s and d.target=p.name)
        order by p.creation""",
        (PROPOSE, frappe.session.user, DECIDE),
        as_dict=True,
    )
    result = []
    for r in rows:
        if json.loads(r.extra_json)["reviewer"] != frappe.session.user:
            continue
        item = pathway.visible(lambda: _review(r))
        if item:
            state, _, _, p = item
            result.append(
                dict(
                    name=r.name,
                    actor=r.actor,
                    number=r.target,
                    patient=r.patient,
                    key=r.encounter_key,
                    reason=p["reason"],
                    report=state["report"],
                    proposed=p["report"],
                    rows=state["rows"],
                    version=state["version"],
                    at=str(r.creation),
                )
            )
    return access.no_store(result)


@business_whitelist(methods=["POST"])
@atomic
def decide(data):
    args = access.payload(data, {"name", "version", "decision", "opinion", "request_id"})
    actor_lock()
    row = frappe.get_doc("Rehab Patient Operation", access.text(args.get("name")))
    decision = args.get("decision")
    if row.action != PROPOSE or decision not in ("approve", "return", "withdraw"):
        tasks._deny()
    if decision == "withdraw":
        if frappe.session.user != row.actor:
            tasks._deny()
        visit = initial._visit(row.encounter_key, row.patient, True)
        state = initial._snapshot(visit, row.encounter_key, True)[0]
        if (
            row.name not in {r.name for r in _pending(row.target, True)}
            or row.target != state["number"]
        ):
            tasks._deny()
    else:
        state, target, stamp, p = _review(row, True)
    if state["version"] != args.get("version"):
        access.fail("报告已变化，请刷新。")
    opinion = tasks._rule(validate_note, args.get("opinion"), "办理意见", True, 1000)
    result = dict(decision=decision, opinion=opinion, actor=frappe.session.user)
    if decision == "approve":
        updated = ledger.append(
            initial.ACTION,
            target,
            request_key(initial.ACTION, args.get("request_id")),
            dict(
                confirmed=True,
                report=initial._content(p["report"], state["rows"], True),
                stamp=stamp,
                sources=[r["name"] for r in state["rows"]],
                previous=row.target,
                proposal=row.name,
                reason=p["reason"],
                opinion=opinion,
                author=row.actor,
            ),
            person=row.patient,
            encounter=row.encounter_key,
        )
        result["number"] = updated.name
    ledger.append(
        DECIDE,
        row.name,
        request_key(DECIDE, args.get("request_id")),
        result,
        person=row.patient,
        encounter=row.encounter_key,
    )
    return access.no_store(result)
