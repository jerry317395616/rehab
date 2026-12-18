"""Consultation handoffs on the retained referral and event ledgers.

A named consult conveys its submitted text only. It grants no permission on the
source chart, admission or orders. Department routing shows no patient details.
"""

import json

import frappe
from frappe.utils import now_datetime

from rehab import charge_access as A, doctor_workstation as W, medical_staff as staff
from rehab import patient_visit_console as V, referral_api as R, referral_rules as rules
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist
from rehab.intake_review import optional
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import actor_lock, checked, request_key, version
from rehab.role_catalog import PHYSICIAN
from rehab.screening_api import atomic

PREFIX = "consult:"
PROFILE = [
    "name",
    "user_id",
    "status",
    "employee",
    "department",
    "practitioner_name",
    staff.COMPANY,
    staff.KIND,
]


def deny():
    A.fail("当前岗位、人员或就诊来源不允许办理此会诊。", frappe.PermissionError)


def physician():
    if PHYSICIAN not in A.roles():
        deny()
    W.clinician()


def doctor(person, company, department):
    if (
        not person
        or not person.user_id
        or person.department != department
        or staff._owned_company(person) != company
        or not staff.doctor_ok(person, company)
        or PHYSICIAN not in frappe.get_roles(person.user_id)
    ):
        return False
    from rehab.role_scope import limits_for

    return all(
        rule
        and rule.get("company") == company
        and ("departments" not in rule or department in rule["departments"])
        for rule in limits_for(person.user_id)
    )


def recipient(user, company, department, patient):
    people = frappe.get_all(
        staff.TYPE,
        filters=dict(status="Active", user_id=user, department=department),
        fields=PROFILE,
        limit_page_length=2,
    )
    if (
        len(people) != 1
        or not doctor(people[0], company, department)
        or not _visible_link("Patient", patient, user)
        or not _visible_link("Company", company, user)
        or not _visible_link("Medical Department", department, user)
    ):
        deny()
    return people[0]


def source(key, patient, lock=False):
    physician()
    visit = W.source(key, active=True, lock=lock)
    assigned = visit.practitioner if visit.doctype == V.PE else visit.primary_practitioner
    if (
        visit.patient != patient
        or not visit.medical_department
        or not assigned
        or assigned not in {d.name for d in W.identities(visit.company)}
        or not staff.doctor_account(frappe.session.user, visit.company)
    ):
        deny()
    if visit.doctype == V.PE:
        if visit.docstatus or not V.clinical_actor(visit):
            A.fail("请从本人未完成的门诊申请会诊。")
    elif visit.status not in ("Admitted", "Discharge Scheduled") or visit.discharge_datetime:
        A.fail("仅支持在院期间申请会诊。")
    return visit


def candidates(company, department, patient, exclude):
    if not _visible_link("Medical Department", department):
        deny()
    rows = frappe.get_all(
        staff.TYPE,
        filters=dict(department=department, status="Active"),
        fields=PROFILE,
        order_by="practitioner_name,name",
        limit_page_length=0,
    )
    result = []
    for person in rows:
        if (
            not person.user_id
            or person.user_id in exclude
            or staff._owned_company(person) != company
        ):
            continue
        if optional(lambda: recipient(person.user_id, company, department, patient)):
            result.append(dict(value=person.name, label=person.practitioner_name))
    return result


def _target(name, company, department, patient, exclude):
    person = frappe.get_doc(staff.TYPE, A.text(name))
    if not person.user_id or person.user_id in exclude:
        deny()
    selected = recipient(person.user_id, company, department, patient)
    if selected.name != person.name:
        deny()
    return selected.user_id


def access(doc, box):
    user = frappe.session.user
    if not doc.request_key.startswith(PREFIX):
        deny()
    if box == "department":
        if staff.department_lead_scope() != (doc.company, doc.target_department):
            deny()
    else:
        physician()
        if box == "sent" and user == doc.requester:
            original = V.checked(doc.encounter_key)
            if (original.patient, original.company) != (doc.patient, doc.company):
                deny()
        elif box == "received" and user == doc.recipient:
            recipient(user, doc.company, doc.target_department, doc.patient)
            V.R.checked(doc.patient)
        else:
            deny()
    if digest(json.loads(doc.application_json)) != doc.application_digest or (
        doc.feedback_json and digest(json.loads(doc.feedback_json)) != doc.feedback_digest
    ):
        A.fail("会诊内容校验失败，请联系管理员。")


def read(name, box, lock=False):
    doc = frappe.get_doc(R.REFERRAL, A.text(name), for_update=lock)
    access(doc, box)
    return doc


def overview(doc, box):
    access(doc, box)
    row = dict(
        name=doc.name,
        company=doc.company,
        modified=str(doc.modified),
        status=doc.status,
        source_department=doc.source_department,
        target_department=doc.target_department,
        expected_at=json.loads(doc.application_json)["expected_at"],
        created=str(doc.creation),
        recipient=frappe.db.get_value("User", doc.recipient, "full_name"),
        kind="inpatient" if doc.encounter_key.startswith("ip:") else "outpatient",
    )
    if box != "department":
        row.update(
            patient=doc.patient,
            patient_name=V.R.checked(doc.patient).patient_name,
            key=doc.encounter_key,
            requester=frappe.db.get_value("User", doc.requester, "full_name"),
        )
    return row


@business_whitelist(methods=["POST"])
def directory(data):
    p = A.payload(data, ("key", "patient", "department", "name", "box"))
    if p.get("name"):
        doc = read(p["name"], p.get("box"))
        return A.no_store(
            dict(
                doctors=candidates(
                    doc.company, doc.target_department, doc.patient, {doc.requester, doc.recipient}
                )
            )
        )
    doc = source(p["key"], p["patient"])
    if p.get("department"):
        return A.no_store(
            dict(
                doctors=candidates(
                    doc.company, A.text(p["department"]), doc.patient, {frappe.session.user}
                )
            )
        )
    return A.no_store(
        dict(
            departments=[
                dict(value=d.name, label=d.name)
                for d in V.choices("Medical Department", limit=None)
            ],
            company=doc.company,
            source=doc.medical_department,
            now=str(now_datetime()),
        )
    )


@business_whitelist(methods=["POST"])
def inbox(data):
    p = A.payload(data, ("box", "status", "page", "keyword"))
    box = p.get("box")
    filters = {"request_key": ["like", PREFIX + "%"]}
    if box == "department":
        scope = staff.department_lead_scope()
        if not scope:
            deny()
        filters.update(company=scope[0], target_department=scope[1])
    elif box in ("sent", "received"):
        physician()
        filters["requester" if box == "sent" else "recipient"] = frappe.session.user
    else:
        deny()
    if p.get("status"):
        if p["status"] not in rules.STATES:
            A.fail("会诊状态无效。")
        filters["status"] = p["status"]
    query = A.text(p.get("keyword"), 100, empty=True).casefold()
    start = (A.integer(p.get("page", 1), 1, 10000) - 1) * 20
    rows = []
    names = frappe.get_all(
        R.REFERRAL,
        filters=filters,
        pluck="name",
        order_by="modified desc,name",
        limit_page_length=R.MAX + 1,
    )
    if len(names) > R.MAX:
        A.fail("会诊记录过多，请先按状态筛选。")
    for name in names:
        try:
            row = overview(frappe.get_doc(R.REFERRAL, name), box)
        except frappe.PermissionError:
            frappe.clear_messages()
            continue
        if query and not any(
            query in str(row.get(k) or "").casefold()
            for k in (
                "name",
                "patient",
                "patient_name",
                "recipient",
                "source_department",
                "target_department",
            )
        ):
            continue
        rows.append(row)
    return A.no_store(dict(rows=rows[start : start + 20], total=len(rows)))


@business_whitelist(methods=["POST"])
def detail(data):
    p = A.payload(data, ("name", "box"))
    box = p.get("box")
    doc = read(p.get("name"), box)
    row = overview(doc, box)
    if box != "department":
        row.update(
            application=json.loads(doc.application_json),
            feedback=json.loads(doc.feedback_json) if doc.feedback_json else None,
        )
    events = frappe.get_all(
        R.EVENT,
        filters=dict(referral=doc.name),
        fields=["action", "actor", "event_time", "reason"],
        order_by="creation asc,name",
        limit_page_length=0,
    )
    row["events"] = [
        dict(
            action=e.action,
            at=str(e.event_time),
            actor=frappe.db.get_value("User", e.actor, "full_name"),
            reason=e.reason if box != "department" else "",
        )
        for e in events
    ]
    return A.no_store(row)


@business_whitelist(methods=["POST"])
@atomic
def submit(data):
    p = A.payload(
        data, ("patient", "key", "modified", "request", "department", "doctor", "content")
    )
    actor_lock()
    user = frappe.session.user
    key = PREFIX + request_key("consult", p.get("request"))
    stamp = digest(p)
    existing = frappe.db.get_value(
        R.REFERRAL, {"request_key": key}, ["name", "request_digest"], as_dict=True
    )
    if existing:
        if existing.request_digest != stamp:
            A.fail("该请求已经用于其他会诊。")
        return A.no_store(overview(read(existing.name, "sent"), "sent"))
    doc = source(p["key"], p["patient"], True)
    A.version(doc, p.get("modified"))
    target = A.text(p.get("department"))
    if not _visible_link("Medical Department", target):
        deny()
    selected = _target(p.get("doctor"), doc.company, target, doc.patient, {user})
    content = checked(rules.application, p["content"])
    if frappe.db.exists(
        R.REFERRAL,
        dict(
            encounter_key=p["key"],
            target_department=target,
            request_key=["like", PREFIX + "%"],
            status=["in", ["Submitted", "Accepted"]],
        ),
    ):
        A.fail("该就诊在目标科室已有待接收或进行中的会诊，请查看原申请。")
    record = R.save(
        frappe.get_doc(
            dict(
                doctype=R.REFERRAL,
                patient=doc.patient,
                company=doc.company,
                encounter_key=p["key"],
                source_department=doc.medical_department,
                requester=user,
                feedback_recipient=user,
                recipient=selected,
                target_department=target,
                status="Submitted",
                application_json=canonical(content),
                application_digest=digest(content),
                request_key=key,
                request_digest=stamp,
            )
        ),
        "submit",
    )
    R.log(record, "Submitted", "")
    R.notify([selected])
    return A.no_store(overview(record, "sent"))


@business_whitelist(methods=["POST"])
@atomic
def process(data):
    p = A.payload(data, ("name", "box", "modified", "action", "reason", "doctor", "content"))
    actor_lock()
    box = p.get("box")
    doc = read(p["name"], box, True)
    version(doc, p.get("modified"))
    action = p.get("action")
    lead = box == "department"
    if lead and action != "transfer":
        deny()
    next_state = checked(
        rules.transition,
        doc.status,
        action,
        is_requester=box == "sent",
        is_recipient=box == "received" or lead,
        is_rehab_clinician=box == "received" or lead,
    )
    reason = checked(
        rules.text,
        p.get("reason") or "",
        "办理原因",
        500,
        action in ("transfer", "return", "correct_feedback"),
    )
    old = doc.recipient
    if action == "transfer":
        doc.recipient = _target(
            p.get("doctor"), doc.company, doc.target_department, doc.patient, {doc.requester, old}
        )
    elif action == "resubmit":
        source(doc.encounter_key, doc.patient, True)
        recipient(old, doc.company, doc.target_department, doc.patient)
        if frappe.db.exists(
            R.REFERRAL,
            dict(
                encounter_key=doc.encounter_key,
                target_department=doc.target_department,
                request_key=["like", PREFIX + "%"],
                status=["in", ["Submitted", "Accepted"]],
            ),
        ):
            A.fail("该就诊在目标科室已有会诊，请核对原申请。")
        content = checked(rules.application, p.get("content"))
        doc.application_json = canonical(content)
        doc.application_digest = digest(content)
    elif action in ("feedback", "correct_feedback"):
        content = checked(rules.feedback, p.get("content"))
        doc.feedback_json = canonical(content)
        doc.feedback_digest = digest(content)
    doc.status = next_state
    R.save(doc, action)
    R.log(doc, action, reason)
    R.notify([old, doc.recipient, doc.requester])
    return A.no_store(dict(name=doc.name, status=doc.status))
