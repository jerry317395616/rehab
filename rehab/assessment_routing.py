"""A signed-off assessment may wait for a scoped department lead; no placeholder assignee."""

import json

import frappe
from frappe.utils import getdate, nowdate

from rehab import assessment_api as tasks, charge_access as A, doctor_workstation as station
from rehab import intake_hub, medical_staff as staff
from rehab.assessment_context import require_initial_date, validate_binding, _inserting
from rehab.assessment_profile_sources import resolved_snapshot, source
from rehab.assessment_rules import digest
from rehab.assessment_runtime import assignment_context
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, request_key
from rehab.role_catalog import LEAD, THERAPIST
from rehab.screening_api import atomic

WAIT = "assessment_department_request"
DONE = "assessment_department_assignment"


def _lead():
    from rehab.console_menu import DISPATCH, require_workstation

    require_workstation(DISPATCH)
    scope = staff.department_lead_scope()
    if not scope:
        tasks._deny("请由本机构本科室的康复科负责人办理。")
    return scope


def departments(company):
    users = frappe.get_all("Has Role", filters={"parenttype": "User", "role": LEAD}, pluck="parent")
    result = set()
    for user in set(users):
        if not frappe.db.exists("User", {"name": user, "enabled": 1, "user_type": "System User"}):
            continue
        persons = frappe.get_all(
            staff.TYPE,
            filters={"status": "Active", "user_id": user},
            fields=["department", "employee", staff.COMPANY],
            limit=2,
        )
        if (
            len(persons) == 1
            and persons[0].department
            and staff._owned_company(persons[0]) == company
            and staff._employee_active(persons[0])
            and tasks._visible_link("Medical Department", persons[0].department)
            and tasks._visible_link("Medical Department", persons[0].department, user)
            and tasks._visible_link("Company", company, user)
        ):
            result.add(persons[0].department)
    return sorted(result)


def _setting(key):
    return dict(
        care_setting="Outpatient" if key.startswith("pe:") else "Inpatient",
        patient_encounter=key[3:] if key.startswith("pe:") else None,
        inpatient_record=key[3:] if key.startswith("ip:") else None,
    )


def _duplicates(patient, company, key, item, lock):
    link = "patient_encounter" if key.startswith("pe:") else "inpatient_record"
    if frappe.db.sql(
        f"""select name from `tabRehab Assessment Task` where patient=%s and company=%s
                and {link}=%s and assessment_template=%s and stage=%s and status in ('Assigned','In Progress')
                and docstatus=0 limit 1"""
        + (" for update" if lock else ""),
        (patient, company, key[3:], item["template"], item["stage"]),
    ):
        frappe.throw("同次就诊已有同阶段、同量表的在办评估，不能重复分派。")


def plan(patient, key, item, lock=False):
    from rehab import clinical_v8_store as store

    visit = store.context(patient, key, "", True)
    department = A.text(item["route_department"])
    if department not in departments(visit.company):
        frappe.throw("接收科室须有本机构有效的科室负责人。")
    if item.get("assignee") or item.get("role") or item.get("reuse_assessment"):
        frappe.throw("科室分派不能同时指定执行人或引用已有待办。")
    if item.get("stage") not in tasks.STAGES or not item.get("due_date"):
        frappe.throw("请核对评估阶段和日期。")
    template = A.text(item.get("template"))
    fields = _setting(key)
    validate_binding(patient, visit.company, **fields, assigning=True)
    require_initial_date(fields["patient_encounter"], item["stage"], item["due_date"])
    if getdate(item["due_date"]) < getdate(nowdate()):
        frappe.throw("不能将已过期的评估交给科室分派。")
    _duplicates(patient, visit.company, key, item, lock)
    doc = source(template, lock=lock)
    snapshot = tasks._rule(resolved_snapshot, doc)
    context = tasks._rule(assignment_context, snapshot, patient, fields["care_setting"], item["stage"])
    return dict(
        existing=[],
        missing=[],
        department=department,
        versions=[[template, digest(snapshot), str(doc.modified), digest(context)]],
    )


def queue_request(doc, item, approved, request):
    if doc.patient_episode:
        frappe.throw("已关联疗程的组合请直接指定评估执行人。")
    current = plan(doc.patient, doc.encounter_key, item, True)
    if approved["versions"] != current["versions"]:
        frappe.throw("量表或适用条件已变化，请重新核对。")
    snapshot = resolved_snapshot(source(item["template"]))
    context = assignment_context(
        snapshot, doc.patient, _setting(doc.encounter_key)["care_setting"], item["stage"]
    )
    intake_hub.append(
        WAIT,
        doc.name,
        request_key(WAIT, request),
        dict(
            department=item["route_department"],
            company=doc.company,
            snapshot=snapshot,
            context=context,
            modified=current["versions"][0][2],
            order_digest=doc.content_digest,
        ),
        person=doc.patient,
        encounter=doc.encounter_key,
    )


def waiting(patient, key, lock=False):
    return frappe.db.sql(
        """select c.content_json from `tabRehab Clinical Workspace` c
        join `tabRehab Patient Operation` w on w.target=c.name and w.action=%s
        where c.kind='AssessmentOrder' and c.patient=%s and c.encounter_key=%s and c.status='Effective'
        and not exists (select 1 from `tabRehab Patient Operation` d where d.target=c.name and d.action=%s)
        """
        + (" for update" if lock else ""),
        (WAIT, patient, key, DONE),
        as_dict=True,
    )


def receipt(name, lock=False):
    rows = frappe.db.sql(
        """select actor,request_id,request_digest,extra_json
        from `tabRehab Patient Operation` where target=%s and action=%s limit 2"""
        + (" for update" if lock else ""),
        (name, DONE),
        as_dict=True,
    )
    if len(rows) > 1:
        frappe.throw("评估分派凭据异常，请核对。")
    return rows[0] if rows else None


def _source(name, scope, lock=False):
    order = frappe.get_doc("Rehab Clinical Workspace", A.text(name), for_update=lock)
    if order.kind != "AssessmentOrder" or order.status != "Effective" or order.company != scope[0]:
        tasks._deny()
    item = json.loads(order.content_json)["item"]
    if item.get("route_department") != scope[1]:
        tasks._deny()
    request = intake_hub.one(WAIT, "target", name, lock)
    if not request or (request.patient, request.encounter_key) != (order.patient, order.encounter_key):
        tasks._deny()
    saved = json.loads(request.extra_json)
    if (
        saved["order_digest"] != order.content_digest
        or saved["company"] != scope[0]
        or saved["department"] != scope[1]
    ):
        tasks._deny()
    return order, item, saved


@business_whitelist(methods=["GET"])
def inbox():
    company, department = _lead()
    records = frappe.db.sql(
        """select c.name,c.patient,c.encounter_key,c.modified,c.content_json
       from `tabRehab Clinical Workspace` c join `tabRehab Patient Operation` w
         on w.target=c.name and w.action=%s and w.patient=c.patient and w.encounter_key=c.encounter_key
       where c.company=%s and c.kind='AssessmentOrder' and c.status='Effective'
       and JSON_UNQUOTE(JSON_EXTRACT(c.content_json,'$.item.route_department'))=%s
       and not exists (select 1 from `tabRehab Patient Operation` d where d.target=c.name and d.action=%s)
       order by c.creation asc""",
        (WAIT, company, department, DONE),
        as_dict=True,
    )
    rows = []
    for r in records:
        item = json.loads(r.content_json)["item"]
        if item.get("route_department") != department:
            continue
        rows.append(
            dict(
                name=r.name,
                patient=r.patient,
                encounter=r.encounter_key[3:],
                modified=str(r.modified),
                template=item["template"],
                stage=item["stage"],
                due_date=item["due_date"],
            )
        )
    return A.no_store(dict(rows=rows, department=department, company=company, date=nowdate()))


def _people(order, department):
    people = frappe.get_all(
        staff.TYPE,
        filters={"status": "Active", "department": department},
        fields=["user_id", "practitioner_name", "employee", staff.COMPANY],
        order_by="practitioner_name",
    )
    options = {}
    for person in people:
        user = person.user_id
        if not user or staff._owned_company(person) != order.company or not staff._employee_active(person):
            continue
        if THERAPIST not in tasks._roles(user):
            continue
        if station.quiet(
            lambda: tasks._eligible_role(
                user, THERAPIST, order.patient, order.company, **_setting(order.encounter_key)
            ),
            validation=True,
        ):
            options[user] = dict(value=user, label=person.practitioner_name or user)
    return list(options.values())


@business_whitelist(methods=["GET"])
def candidates(name):
    scope = _lead()
    order, _, _ = _source(name, scope)
    if receipt(name):
        frappe.throw("此医嘱已分派。")
    return A.no_store(_people(order, scope[1]))


@business_whitelist(methods=["POST"])
@atomic
def assign(data):
    p = A.payload(data, {"name", "modified", "assignee", "request_id"})
    actor_lock()
    scope = _lead()
    name = A.text(p.get("name"))
    order, item, saved = _source(name, scope, True)
    rid = request_key(DONE, p.get("request_id"))
    prior = receipt(name, True)
    if prior:
        if (
            prior.request_id == rid
            and prior.actor == frappe.session.user
            and prior.request_digest == digest(p)
        ):
            return A.no_store(json.loads(prior.extra_json))
        frappe.throw("此医嘱已办理，请刷新待分派清单。")
    A.version(order, p.get("modified"))
    key = order.encounter_key
    setting = _setting(key)
    visit = frappe.get_doc(
        "Patient Encounter" if key.startswith("pe:") else "Inpatient Record", key[3:], for_update=True
    )
    if (
        visit.patient != order.patient
        or visit.company != order.company
        or visit.docstatus == 2
        or (key.startswith("pe:") and (visit.docstatus or visit.status in ("Cancelled", "Completed")))
    ):
        frappe.throw("原就诊已关闭或变更，不能继续分派。")
    require_initial_date(setting["patient_encounter"], item["stage"], item["due_date"])
    user = A.text(p.get("assignee"))
    if user not in {r["value"] for r in _people(order, scope[1])}:
        tasks._deny("执行人不属于接收科室或缺少本次评估权限。")
    snapshot = saved["snapshot"]
    template = frappe.get_doc("Patient Assessment Template", item["template"], for_update=True)
    if (
        str(template.modified) != saved["modified"]
        or snapshot["template"] != item["template"]
        or digest([[item["template"], digest(snapshot), str(template.modified), digest(saved["context"])]])
        != json.loads(order.content_json)["template_source_digest"]
    ):
        frappe.throw("量表已修订，请由医师核对后重新开立。")
    if snapshot["algorithm"] == "sum-options-integer-v2" and not tasks._scoring_fields_allowed(user):
        tasks._deny()
    if saved["context"] and not tasks._rule_fields_allowed(user):
        tasks._deny()
    frappe.db.sql("select name from tabPatient where name=%s for update", order.patient)
    _duplicates(order.patient, order.company, key, item, True)
    token = _inserting.set((rid, order.patient, user, item["template"], scope[1]))
    try:
        result = tasks._insert_prepared(
            patient=order.patient,
            company=order.company,
            department=scope[1],
            stage=item["stage"],
            due_date=item["due_date"],
            remarks=item["notes"],
            request_key=rid,
            payload_digest=digest(p),
            prepared=[
                (dict(template=item["template"], assignee=user, role=THERAPIST), snapshot, saved["context"])
            ],
            routed=True,
            **setting,
        )
    finally:
        _inserting.reset(token)
    detail = dict(task=result["tasks"][0]["name"], assignee=user)
    intake_hub.append(DONE, name, rid, detail, person=order.patient, encounter=key, stamp=digest(p))
    return A.no_store(detail)


def reviewer_of(task):
    return bool(
        frappe.db.sql(
            """select c.name from `tabRehab Patient Operation` p
        join `tabRehab Clinical Workspace` c on c.name=p.target and c.patient=p.patient and c.encounter_key=p.encounter_key
        where p.action=%s and p.request_id=%s and p.actor=%s and p.patient=%s and c.company=%s
        and c.reviewer=%s and c.kind='AssessmentOrder' and c.status='Effective'
        and JSON_UNQUOTE(JSON_EXTRACT(p.extra_json,'$.task'))=%s limit 1""",
            (
                DONE,
                task.request_key,
                task.assigned_by,
                task.patient,
                task.company,
                frappe.session.user,
                task.name,
            ),
        )
    )
