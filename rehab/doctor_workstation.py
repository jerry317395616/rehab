"""Physician workspace over existing visits and clinical commands.

This module owns no patient, order, task or signature copies. The clinical V8
commands remain the only writer, including their durable request receipts.
"""
from rehab.function_access import business_whitelist
import json
from uuid import uuid4

import frappe
from frappe.utils import getdate, now_datetime
from rehab import charge_access as A, patient_visit_console as V
from rehab import clinical_v8_store as S, clinical_v8_api as C, clinical_v8_orders as O
from rehab.assessment_rules import digest
from rehab import doctor_overview as overview
from rehab.screening_api import atomic
from rehab.medical_staff import doctor_account

API = "doctor-workstation-v1"
KINDS = ("Treatment", "Assessment")
SUBMITTED_ORDER_DRAFTS = ("Pending Review", "Completed")
NATIVE_FIELDS = ("patient", "company", "clinical_department", "therapy_type", "rehab_order_item", "sessions_planned", "start_date", "end_date", "frequency", "clinical_notes", "status", "requested_by", "clinical_reviewer", "patient_encounter", "inpatient_record", "order_term", "prescription_json")


def access():
    from rehab.console_menu import DOCTOR_WORKSTATION, require_workstation

    require_workstation(DOCTOR_WORKSTATION)
    V.access()
    if not (A.can("Rehab Order", "read") or S.doctor()):
        A.fail("缺少康复医嘅读取或临床开立权限。", frappe.PermissionError)


def identities(company=""):
    fields = ("user_id", "status", "practitioner_name", "department")
    if not A.can("Healthcare Practitioner", "read") or not set(fields).issubset(A.fields("Healthcare Practitioner", fields)):
        return []
    if not doctor_account(frappe.session.user, company):
        return []
    return A.query("Healthcare Practitioner", fields=["name", *fields], filters={"user_id": frappe.session.user, "status": "Active"}, limit=101)


def clinician():
    access()
    if not identities() or not S.doctor():
        A.fail("开立医嘱须由当前账号关联的启用医生本人办理，并具有康复医师岗位授权。", frappe.PermissionError)
    S.access()


def source(key, expected=None, active=False, lock=False):
    doc = V.checked(key, lock=lock)
    if expected is not None:A.version(doc, expected)
    if doc.docstatus == 2 or doc.status in ("Cancelled", "Discharged", "Admission Scheduled"):
        if active:A.fail("该就诊已关闭、作废或尚未入院，不能开立新的医嘱。")
    if active:
        if not identities(doc.company):A.fail("当前医生档案未启用或不属于本次就诊机构。",frappe.PermissionError)
        if doc.doctype == V.PE and not V.occurred(doc):A.fail("就诊尚未实际发生，不能提前开立临床医嘱。")
        S.context(doc.patient, key, active=True)
    return doc


def current_context(doc):
    return dict(key=("pe:" if doc.doctype == V.PE else "ip:")+doc.name,
                modified=str(doc.modified), patient=doc.patient, company=doc.company,
                department=doc.medical_department)


def author_allowed(doc, has_identity=None):
    if has_identity is None:
        has_identity = bool(identities())
    return bool(has_identity and S.doctor() and doc.author == frappe.session.user)


@business_whitelist(methods=["GET"])
def get_review_requirement(key, kind, therapy_type="", template="", order_item=""):
    clinician()
    visit = source(key, active=True)
    if kind not in KINDS:
        A.fail("医嘱类型无效。")
    links = (("Therapy Type", therapy_type), ("Rehab Order Item", order_item)) if kind == "Treatment" else (("Patient Assessment Template", template),)
    for doctype, name in links:
        if name:
            A.checked(doctype, A.text(name))
    item = dict(kind=kind, therapy_type=therapy_type, template=template, order_item=order_item)
    result = O.review_for_item(item, visit.company)
    if kind == "Treatment" and therapy_type:
        from rehab.treatment_execution_role import DEFAULT, FIELD, LABELS, project_role
        if FIELD in A.fields("Therapy Type", (FIELD,)):
            role = project_role(therapy_type)
            if role != DEFAULT:
                result["execution_role_label"] = LABELS.get(role, role)
    return A.no_store(result)


@business_whitelist(allow_guest=True, methods=["GET"])
def get_options():
    from rehab.followup_api import can_plan, source_fields_allowed
    from rehab.scale_bank import review_inbox_eligible
    from rehab.plan_review_inbox import eligible as plan_review_eligible
    from rehab import medical_templates
    access(); doctors = identities()
    patient_sources = []
    for kind, dt in (("outpatient", V.PE), ("inpatient", V.IP)):
        if V.readable(dt):
            fields = A.fields(dt, ("status", "encounter_date"))
            if "status" in fields:
                patient_sources.append(dict(kind=kind, today=kind == "outpatient" and "encounter_date" in fields))
    return A.no_store(dict(doctor=[dict(value=r.name,label=r.practitioner_name,department=r.department) for r in doctors],
        patient_sources=patient_sources, followup=can_plan(), followup_inbox=source_fields_allowed(),
        outpatient_followup=bool(doctors and S.doctor() and V.readable(V.PE)),
        can_review_scales=review_inbox_eligible(),
        can_review_plans=bool(doctors and plan_review_eligible()),
        can_review_templates=bool(doctors and medical_templates.can_access() and
                                  (medical_templates.reviewer() or medical_templates.review_companies())),
        can_open=bool(doctors and S.doctor()), can_review=bool(doctors and S.clinical()),
        notice="" if doctors and S.doctor() else "当前账号可按授权调阅；开立需关联启用医生档案及康复医师岗位。",
        site_now=str(now_datetime()), timezone=frappe.get_system_settings("time_zone")))


@business_whitelist(allow_guest=True, methods=["GET"])
def get_patients(keyword="", kind="outpatient", scope="mine", view="today", current=1, page_size=10):
    access()
    if scope not in ("mine", "authorized"):A.fail("患者范围无效。")
    if kind not in ("outpatient", "inpatient"):A.fail("就诊类型无效。")
    if view not in ("today","current","history"):A.fail("就诊视图无效。")
    doctors = identities()
    if scope == "mine" and not doctors:return A.no_store(dict(data=[],total=0,success=True))
    if scope=="authorized" or len(doctors)==1:
        return A.no_store(V.get_visits(keyword=keyword,kind=kind,view=view,practitioner=doctors[0].name if scope=="mine" else "",current=current,page_size=page_size))
    # Native visit/patient/company/department permissions are applied before
    # the workstation's optional personal filter and before pagination.
    rows=[]
    for page in range(1,102):
        part=V.get_visits(keyword=keyword,kind=kind,view=view,current=page,page_size=100)
        rows.extend(part["data"])
        if len(rows)>=part["total"]:break
    else:A.fail("就诊超过查询范围，请缩小患者检索。")
    if scope=="mine":rows=[r for r in rows if r.get("practitioner") in {d.name for d in doctors}]
    size=A.integer(page_size,1,100);offset=(A.integer(current,1,100000)-1)*size
    return A.no_store(dict(data=rows[offset:offset+size],total=len(rows),success=True))


def _picker_visits(kind, scope, view, **filters):
    access()
    if kind not in ("outpatient", "inpatient"):
        A.fail("就诊类型无效。")
    if scope not in ("mine", "authorized"):
        A.fail("患者范围无效。")
    practitioners = tuple(doctor.name for doctor in identities()) if scope == "mine" else ()
    if scope == "mine" and not practitioners:
        return []
    return V.visit_rows(kind=kind, view=view, practitioners=practitioners, **filters)


@business_whitelist(methods=["GET"])
def get_patient_choices(keyword="", kind="outpatient", scope="mine", view="today", current=1, page_size=10):
    if view not in ("today", "current", "history"):
        A.fail("就诊视图无效。")
    rows = _picker_visits(kind, scope, view, keyword=keyword, patient_search=True)
    patients = {}
    for _, patient, _ in rows:
        patients.setdefault(patient.name, patient)
    size = A.integer(page_size)
    offset = (A.integer(current, 1, 100000) - 1) * size
    data = []
    for patient in list(patients.values())[offset:offset + size]:
        info = V.R.public(patient)
        data.append(dict(patient=patient.name, patient_name=patient.patient_name,
                         sex=frappe._(info["sex"]) if info.get("sex") else None, age=info.get("age")))
    return A.no_store(dict(data=data, total=len(patients)))


@business_whitelist(methods=["GET"])
def get_patient_encounters(patient, kind="outpatient", scope="mine", current=1, page_size=10):
    rows = _picker_visits(kind, scope, "all", patient=A.text(patient))
    page = V.visit_page(rows, current, page_size)
    fields = ("key", "name", "kind", "patient_name", "company", "department", "date", "time", "status", "reception_state")
    page["data"] = [{key: row.get(key) for key in fields} for row in page["data"]]
    return page


def quiet(fn, validation=False):
    messages=list(frappe.local.message_log or [])
    try:return fn()
    except frappe.PermissionError:return None
    except frappe.ValidationError:
        if validation:return None
        raise
    finally:frappe.local.message_log=messages


def native_row(doc, has_identity=None):
    if has_identity is None:
        has_identity = bool(identities())
    A.require("Rehab Order","read",doc)
    if not set(NATIVE_FIELDS).issubset(A.fields("Rehab Order",NATIVE_FIELDS)):A.fail("缺少医嘱临床字段读取权限。",frappe.PermissionError)
    return dict(name=doc.name,doctype="Rehab Order",kind="Treatment",title=doc.get("rehab_order_item") or doc.therapy_type,
        status=doc.status,modified=str(doc.modified),author=doc.requested_by,reviewer=doc.clinical_reviewer,
        created_at=str(doc.creation),date=str(doc.start_date),order_term=doc.order_term,sessions=doc.sessions_planned,
        order_items=[dict(kind="Treatment", order_item=doc.get("rehab_order_item"), therapy_type=doc.therapy_type,
                          start_date=str(doc.start_date) if doc.start_date else None,
                          end_date=str(doc.end_date) if doc.end_date else None, sessions=doc.sessions_planned,
                          **overview.schedule_fields(doc.get("prescription_json")))],
        can_review=bool(has_identity and S.clinical() and doc.clinical_reviewer==frappe.session.user and doc.status=="Pending Review" and A.can("Rehab Order","write",doc)),
        can_cancel=bool(has_identity and doc.requested_by==frappe.session.user and doc.status=="Draft" and A.can("Rehab Order","write",doc)),
        can_edit=bool(has_identity and S.doctor() and doc.requested_by==frappe.session.user and doc.status in ("Draft","Rejected") and A.can("Rehab Order","write",doc)),
        can_continue=bool(has_identity and doc.requested_by==frappe.session.user and doc.status=="Authorized"
            and doc.docstatus!=2 and doc.order_term=="Long Term" and doc.end_date and doc.rehab_order_item),
        can_stop=bool(has_identity and doc.status in ("Pending Review","Awaiting Signature","Authorized") and __import__('rehab.treatment_hold_api',fromlist=['can_stop']).can_stop()))


def treatment_order_links(content):
    items = content.get("items", [])
    links = {}
    for result in content.get("native_orders") or []:
        if not isinstance(result, dict):
            continue
        index = result.get("index")
        name = result.get("name")
        if (
            type(index) is int and 0 <= index < len(items)
            and isinstance(items[index], dict)
            and items[index].get("kind") == "Treatment"
            and result.get("doctype") in (None, "", "Rehab Order")
            and isinstance(name, str) and name
        ):
            links[index] = name
    return links


def workspace_row(doc, visible_orders=None, visible_assessments=None, has_identity=None):
    if has_identity is None:
        has_identity = bool(identities())
    row=S.public(doc)
    direct = doc.kind == "AssessmentOrder" and row.get("content", {}).get("issue_method") == "Direct" and doc.author == frappe.session.user
    row.update(doctype=S.RECORD,created_at=str(doc.creation),
        title=(row.get("content",{}).get("item",{}).get("template") or doc.title),
        can_edit=bool(author_allowed(doc, has_identity) and doc.status in ("Draft","Returned")),
        can_review=bool(has_identity and S.clinical() and doc.kind=="AssessmentOrder" and doc.status=="Pending Review" and doc.reviewer==frappe.session.user and __import__('rehab.assessment_api',fromlist=['_can_assign'])._can_assign()),
        can_cancel=bool(author_allowed(doc, has_identity) and doc.status in (("Pending Review","Returned") if doc.kind=="AssessmentOrder" else ("Draft",))),
        can_stop=bool(has_identity and doc.kind=="AssessmentOrder" and doc.status in ("Pending Signature","Effective") and doc.reviewer==frappe.session.user and (S.clinical() or direct and S.doctor()) and __import__('rehab.assessment_api',fromlist=['_can_assign'])._can_assign()))
    content = row.pop("content", {})
    items = content.get("items", []) if doc.kind == "OrderDraft" else [content.get("item", {})]
    if doc.kind == "OrderDraft" and doc.status in SUBMITTED_ORDER_DRAFTS:
        links = treatment_order_links(content)
        represented = {idx for idx, name in links.items() if name in (visible_orders or ())}
        for result in content.get("native_orders") or ():
            if not isinstance(result, dict) or result.get("doctype") != S.RECORD:
                continue
            idx, name = result.get("index"), result.get("name")
            if (type(idx) is int and 0 <= idx < len(items) and isinstance(name, str)
                    and isinstance(items[idx], dict) and items[idx].get("kind") == "Assessment"
                    and (doc.name, name) in (visible_assessments or ())):
                represented.add(idx)
        if represented:
            items = [item for index, item in enumerate(items) if index not in represented]
            if not items:
                return None
    if doc.kind=="AssessmentOrder" and doc.status=="Effective" and items[0].get("route_department"):
        from rehab.assessment_routing import receipt
        row["awaiting_department"]=not bool(receipt(doc.name))
    summary_fields = ("kind", "order_item", "therapy_type", "start_date", "end_date", "sessions",
                      "template", "stage", "due_date", "route_department")
    row["order_items"] = [dict({key: item.get(key) for key in summary_fields},
                               **overview.schedule_fields(item.get("prescription")))
                          for item in items if isinstance(item, dict) and item.get("kind") in KINDS]
    return row


def _progress_sources(doctype, names, visit, statuses, extra):
    from collections import defaultdict

    fields = ["rehab_order", "patient", "company", "therapy_type", *extra]
    A.require(doctype, "read")
    if set(A.fields(doctype, fields)) != set(fields):
        A.fail("医嘱进度所需的来源字段不可读。", frappe.PermissionError)
    filters = {"rehab_order": ["in", names], **statuses}
    visible = A.query(doctype, fields=["name", "docstatus", *fields], filters=filters, limit=20001)
    if len(visible) > 20000:
        return None, None
    # A filtered list must not make a partly visible order appear unbooked or completed.
    # These totals are completeness checks only. Never publish counts from an unfiltered query.
    totals = frappe.get_all(doctype, filters=filters, fields=["rehab_order", {"COUNT": "name", "as": "total"}],
                            group_by="rehab_order", order_by=None, limit_page_length=len(names))
    grouped = defaultdict(list)
    for row in visible:
        if (row.patient, row.company) == (visit.patient, visit.company):
            grouped[row.rehab_order].append(row)
    return grouped, {r.rehab_order: r.total for r in totals}


def _add_progress(visit, rows, *, include_bookings=False, checked_orders=None):
    from rehab.physician_order_progress import summaries

    quiet(lambda: _native_progress(visit, rows, include_bookings=include_bookings), validation=True)
    missing = {r["name"]: r for r in rows if r["status"] == "Authorized"
               and r.get("author") == frappe.session.user and r.get("progress") is None}
    if not missing:
        return
    sources = ([checked_orders[name] for name in missing] if checked_orders is not None
               else [A.checked("Rehab Order", name) for name in missing])
    for name, info in summaries(visit, sources).items():
        row = missing[name]
        row["progress"] = info["progress"]
        if include_bookings:
            row["booked"] = row["progress"]["booked"] = info["booked"]
        row["execution_stage"] = info["stage"]


def _native_progress(visit, rows, *, include_bookings=False):
    from rehab.schedule_view_rules import OCCUPIED, treatment_progress

    orders = {r["name"]: r for r in rows if r["status"] == "Authorized"}
    if not orders:
        return
    for row in orders.values():
        row["progress"] = None
    names = list(orders)
    tasks, task_counts = _progress_sources("Rehab Treatment Task", names, visit,
                                          {"status": ["in", sorted(OCCUPIED)]}, ["status", "therapy_session"])
    if include_bookings and tasks is not None:
        # A missing Therapy Session permission must not obscure fully visible appointments.
        for name,row in orders.items():
            visible=tasks.get(name,[])
            if len(visible)==task_counts.get(name,0) and all(
                b.therapy_type==row["order_items"][0]["therapy_type"] for b in visible
            ):
                row["booked"]=sum(b.status in ("Scheduled","Accepted") for b in visible)
    sessions, session_counts = _progress_sources("Therapy Session", names, visit,
                                                {"docstatus": ["!=", 2]}, ["rehab_treatment_task"])
    if tasks is None or sessions is None:
        return
    for name, row in orders.items():
        bookings, treatments = tasks.get(name, []), sessions.get(name, [])
        if len(bookings) != task_counts.get(name, 0) or len(treatments) != session_counts.get(name, 0):
            continue
        if any(r.therapy_type != row["order_items"][0]["therapy_type"] for r in (*bookings, *treatments)):
            continue
        try:
            progress = treatment_progress(bookings, treatments, row["sessions"])
        except (TypeError, ValueError):
            continue
        if progress["used"] <= progress["planned"]:
            row["progress"] = {k: progress[k] for k in ("completed", "planned", "reserved", "remaining")}
            if include_bookings:
                row["progress"]["booked"] = row["booked"]
            row["execution_stage"] = overview.execution_stage(bookings, progress)
    quiet(lambda: overview.live_stages(visit, orders.values(), tasks), validation=True)
    quiet(lambda: overview.routing_stages(orders.values(), now_datetime()), validation=True)


def add_stop_states(visit, rows):
    """Project the order's execution restriction, never the hold reason or author."""
    from rehab.treatment_hold_api import clinical_manager

    visible = {row["name"]: row for row in rows}
    if not visible:
        return
    holds = frappe.get_all(
        "Rehab Treatment Hold",
        filters={
            "patient": visit.patient,
            "company": visit.company,
            "encounter_key": current_context(visit)["key"],
            "status": "Stopped",
            "rehab_order": ["in", list(visible)],
        },
        fields=["rehab_order", "scope_starts_at", "paused_at", "paused_by"],
        order_by="scope_starts_at asc",
    )
    now = now_datetime()
    for hold in holds:
        row = visible[hold.rehab_order]
        if "stop_state" in row:
            continue
        row["stop_state"] = (
            "Scheduled" if hold.scope_starts_at and hold.scope_starts_at > now else "Stopped"
        )
        if clinical_manager() or hold.paused_by == frappe.session.user:
            row["stop_at"] = str(hold.scope_starts_at or hold.paused_at or "")
        if "can_stop" in row:
            row["can_stop"] = False


def records(doc, has_identity=None):
    if has_identity is None:
        has_identity = bool(identities())
    key=current_context(doc)["key"];field="patient_encounter" if doc.doctype==V.PE else "inpatient_record";rows=[]
    checked_orders = {}
    if A.can("Rehab Order","read"):
        for r in A.query("Rehab Order",fields=["name"],filters={"patient":doc.patient,"company":doc.company,field:doc.name},order_by="creation desc",limit=201):
            order = quiet(lambda: A.checked("Rehab Order", r.name))
            value = quiet(lambda: native_row(order, has_identity)) if order else None
            if value:
                rows.append(value)
                checked_orders[r.name] = order
    by_order = {row["name"]: row for row in rows}
    visible_orders = set(by_order)
    if len(rows)>200:A.fail("本次就诊医嘱超过200条，请在原医嘱管理中缩小状态范围核对。")
    add_stop_states(doc, rows)
    quiet(lambda: _add_progress(doc, rows, checked_orders=checked_orders), validation=True)
    if quiet(lambda:S.context(doc.patient,key)) is not None:
        sources = frappe.get_all(S.RECORD, filters={"patient":doc.patient,"company":doc.company,
            "encounter_key":key,"kind":["in",["OrderDraft","AssessmentOrder"]]},
            fields=["name", "kind"], order_by="creation desc")
        # Work out which assessment rows the operator can actually see before collapsing
        # submitted batches. Preserve the original creation order, including timestamp ties.
        visible_assessments, projected = set(), {}
        for entry in sorted(sources, key=lambda r: r.kind != "AssessmentOrder"):
            def read():
                item=S.read(entry.name)
                # A shared clinical source is not an authorization to edit or
                # expose another doctor's unsubmitted personal draft.
                if item.kind=="OrderDraft" and item.status=="Draft" and item.author!=frappe.session.user:return None
                if item.kind=="OrderDraft" and item.status in SUBMITTED_ORDER_DRAFTS:
                    from rehab.order_continuity import linked_pairs
                    for ref, target in linked_pairs(json.loads(item.content_json)):
                        if ref["source"] in by_order and target in by_order:
                            by_order[target]["continued_from"] = dict(mode=ref["mode"], name=ref["source"])
                            if by_order[target]["status"] not in ("Rejected","Cancelled"):
                                by_order[ref["source"]]["continued_to"] = target
                                by_order[ref["source"]]["can_continue"] = False
                return workspace_row(item, visible_orders, visible_assessments, has_identity)
            value=quiet(read)
            if value:
                projected[entry.name] = value
                if entry.kind == "AssessmentOrder" and value.get("source_doctype") == S.RECORD:
                    visible_assessments.add((value.get("source_name"), entry.name))
            if len(rows) + len(projected)>200:A.fail("本次就诊医嘱超过200条，请在原医嘱管理中缩小状态范围核对。")
        rows.extend(projected[r.name] for r in sources if r.name in projected)
    from rehab.order_continuity_rules import attention
    today = now_datetime().date()
    for order in by_order.values():
        order["attention"] = attention(order, today)
    return rows


@business_whitelist(methods=["GET"])
def prepare_continuation(patient, key, name, modified, mode):
    from rehab.doctor_library import _schedule
    from rehab.order_continuity import inspect

    clinician()
    visit = source(key, active=True)
    if patient != visit.patient:
        S.deny()
    A.require("Rehab Order", "create")
    doc, baseline, _ = inspect(patient, key, visit.company, mode, name, modified)
    schedule = _schedule(doc.prescription_json)
    if not schedule:
        A.fail("无法核实原医嘱频次，请先核对原始处方。")
    return A.no_store(dict(patient=patient, key=key, mode=mode, baseline=baseline, schedule=schedule))


@business_whitelist(allow_guest=True, methods=["GET"])
def get_context(key):
    access();doc=source(key);details=V.get_detail(key)
    has_identity = bool(identities())
    can_open=bool(has_identity and S.doctor() and quiet(lambda:source(key,active=True),validation=True))
    history=[]
    if A.can("Rehab Assessment Task","read"):
        from rehab.assessment_progress import overview_point
        order_by = "assessed_at desc,creation desc" if A.fields("Rehab Assessment Task", ["assessed_at"]) else "creation desc"
        for row in A.query("Rehab Assessment Task",fields=["name"],filters={"patient":doc.patient,"company":doc.company,"status":"Completed","docstatus":1},order_by=order_by,limit=21):
            task=quiet(lambda:overview_point(row.name,doc),validation=True)
            if task:
                history.append(task)
    from rehab.intake_review import allergy
    risk_source = quiet(lambda: allergy(doc)) if has_identity and S.doctor() else None
    return A.no_store(dict(context=current_context(doc),visit=details,records=records(doc, has_identity),
        allergy=risk_source,can_open=can_open,assessment_history=history[:20],history_truncated=len(history)>20))


def _interruption_visit(key):
    clinician()
    visit = source(key)
    if not identities(visit.company):
        A.fail("请核对本次就诊机构的医生档案。", frappe.PermissionError)
    return dict(company=visit.company, patient=visit.patient, encounter_key=current_context(visit)["key"])


def _interruption_for_visit(visit, name, lock=False):
    from rehab import interruption_api as handoff

    name = A.text(name)
    if not frappe.db.exists(handoff.HANDOFF, {**visit, "treatment_task": name}):
        handoff.deny()
    task, order, run, row = handoff.source(name, lock=lock)
    if (not row or row.treatment_task != task.name or any(run.get(k) != v for k, v in visit.items())
            or not (row.receiver == frappe.session.user or handoff.can_review(order))):
        handoff.deny()
    return task, order, run, row


@business_whitelist(methods=["GET"])
def get_interruptions(key):
    from rehab import interruption_api as handoff

    visit = _interruption_visit(key)
    names = frappe.get_all(handoff.HANDOFF, filters=visit, pluck="treatment_task",
                           order_by="creation desc", limit_page_length=201)
    if len(names) > 200:
        A.fail("本次就诊中断记录过多，请按任务核对。")
    rows = []
    for name in names:
        checked = quiet(lambda: _interruption_for_visit(visit, name))
        if not checked:
            continue
        task, _, run, row = checked
        events = handoff.events(row)
        status = ("MakeupScheduled" if handoff.makeup(events) else
                  "Reviewed" if handoff.last_review(events) else "PendingReview")
        staff_name = handoff.execution.workstation.staff_name
        rows.append(dict(name=task.name, patient=task.patient, patient_name=task.patient_name,
                         execution=run.name, actual_end=run.actual_end, therapy_type=task.therapy_type,
                         actor_name=staff_name(run.actor), receiver_name=staff_name(row.receiver), status=status))
    return A.no_store(dict(rows=rows, total=len(rows)))


@business_whitelist(methods=["GET"])
def get_interruption(key, name):
    from rehab import interruption_api as handoff

    return A.no_store(handoff._state(*_interruption_for_visit(_interruption_visit(key), name)))


@business_whitelist(methods=["POST"])
@atomic
def receive_interruption(key, name, acknowledged, request_id):
    from rehab import interruption_api as handoff

    task, *_ = _interruption_for_visit(_interruption_visit(key), name, lock=True)
    return A.no_store(handoff.receive(task.name, request_id, acknowledged))


@business_whitelist(methods=["POST"])
@atomic
def review_interruption(key, name, decision, content, expected_review, request_id, acknowledged):
    from rehab import interruption_api as handoff

    task, *_ = _interruption_for_visit(_interruption_visit(key), name, lock=True)
    return A.no_store(handoff.review(task.name, decision, content, expected_review, request_id, acknowledged))


def project_care_field(doc, care_setting):
    from rehab.therapy_properties import CARE

    allowed = ("Inpatient", "Bedside") if doc.doctype == V.IP else ("Outpatient",)
    care_setting = care_setting or allowed[0]
    if care_setting not in allowed:
        A.fail("医嘱执行场景须与本次门诊或住院一致。")
    return CARE[care_setting]


def treatment_project_choices(keyword, care_field, selected, *, directory=False):
    from rehab.project_availability import active_filters
    from rehab.prescription_rules import project_duration
    from rehab.therapy_catalog import DURATION_RANGE, TYPE

    A.require(TYPE, "read")
    filters = active_filters(**{care_field: 1})
    if not set(filters).issubset(A.fields(TYPE, tuple(filters))):
        A.fail("缺少治疗项目状态或适用场景字段权限。", frappe.PermissionError)
    labels = A.fields(TYPE, ("rehab_display_label", "rehab_treatment_code", "therapy_type"))
    grouping = A.fields(TYPE, ("rehab_category_ref", "rehab_category", "rehab_search_code")) if directory else []
    from rehab.treatment_execution_role import FIELD as role_field, DEFAULT as role_default
    show_role = directory and role_field in A.fields(TYPE, (role_field,))
    duration_fields = ("default_duration", *DURATION_RANGE)
    has_duration = set(duration_fields).issubset(A.fields(TYPE, duration_fields))
    fields = ["name", *labels, *grouping, *(duration_fields if has_duration else ())]
    if show_role:
        fields.append(role_field)
    pattern = A.like(keyword)
    rows = A.query(
        TYPE, fields=fields, filters=filters,
        or_filters={field: ["like", pattern] for field in ("name", *labels)} if keyword else None,
        limit=None if directory else 50, order_by="name",
    )
    if selected and selected not in {row.name for row in rows}:
        rows.extend(A.query(TYPE, fields=fields, filters={**filters, "name": selected}, limit=1))
    choices = []
    for row in rows:
        label = row.get("rehab_display_label") or row.get("therapy_type") or row.name
        code = row.get("rehab_treatment_code") or row.name
        choice = dict(value=row.name, label=f"{label} · {code}" if code != label else label)
        if directory:
            choice.update({field: row.get(field) for field in grouping})
            if show_role:
                choice["execution_role"] = row.get(role_field) or role_default
        if has_duration:
            try:
                choice['duration_defaults'] = project_duration(*(row.get(field) for field in duration_fields))
            except ValueError:
                choice['duration_error'] = '请在治疗项目管理中配置有效的默认时长和允许范围。'
        else:
            choice['duration_error'] = '当前账号缺少读取治疗项目时长的权限。'
        choices.append(choice)
    return choices


def linked_order_item_choices(therapy_type, care_field):
    from frappe.utils import cint
    from rehab.order_classification import treatment_filters
    from rehab.project_availability import require_active
    from rehab.therapy_catalog import ORDER_TABLE, TYPE, order_items

    project = A.checked(TYPE, therapy_type)
    if not {"rehab_order_items", care_field, "disabled", "rehab_catalog_disabled"}.issubset(
        A.fields(TYPE, ("rehab_order_items", care_field, "disabled", "rehab_catalog_disabled"))
    ) or "order_item" not in A.fields(ORDER_TABLE, ("order_item",), parent=TYPE):
        A.fail("缺少治疗项目关联或适用场景字段权限。", frappe.PermissionError)
    require_active([project.name])
    if not cint(project.get(care_field)):
        A.fail("所选治疗项目不适用于当前执行场景，请重新选择。")

    item_type = "Rehab Order Item"
    A.require(item_type, "read")
    if not {"item_name", "disabled"}.issubset(A.fields(item_type, ("item_name", "disabled"))):
        A.fail("缺少医嘱项目名称或状态字段权限。", frappe.PermissionError)
    names = order_items(project.name)
    if not names:
        return []
    fields = A.fields(item_type, ("item_name", "code", "default_sessions", "order_term"))
    rows = A.query(
        item_type, fields=["name", *fields],
        filters=treatment_filters() & frappe.qb.DocType(item_type).name.isin(names),
        limit=None, order_by="item_name,name",
    )
    preferred = project.get("rehab_default_order_item") if A.fields("Therapy Type", ["rehab_default_order_item"]) else None
    return [dict(value=row.name, label=f"{row.item_name} · {row.get('code') or row.name}",
                 **({"preferred": True} if preferred == row.name else {}),
                 sessions=row.get("default_sessions"), order_term=row.get("order_term")) for row in rows]


def _assessors(doc, keyword):
    from functools import partial
    from rehab import assessment_api

    if not assessment_api._can_assign():
        assessment_api._deny("当前岗位不能分派评估任务。")
    visit = dict(patient=doc.patient, company=doc.company)
    if doc.doctype == V.IP:
        visit.update(care_setting="Inpatient", inpatient_record=doc.name)
    elif doc.doctype == V.PE:
        visit.update(care_setting="Outpatient", patient_encounter=doc.name)
    else:
        A.fail("请选择有效就诊。")
    result = []
    for row in C._directory_rows(doc.company, keyword):
        roles = [
            role for role in row["roles"] if role in assessment_api.ASSESSOR_ROLES
            and quiet(partial(assessment_api._eligible_role, row["value"], role, **visit), validation=True)
        ]
        if roles:
            result.append(dict(row, roles=roles))
            if len(result) == 30:
                break
    return result


@business_whitelist(allow_guest=True, methods=["GET"])
def references(key, kind, keyword="", order_item="", therapy_type="", care_setting=""):
    clinician();doc=source(key,active=True);keyword=A.text(keyword,120,empty=True)
    if kind == "treatment_project":
        return A.no_store(treatment_project_choices(
            keyword, project_care_field(doc, care_setting), A.text(therapy_type, empty=True),
        ))
    if kind == "linked_order_item":
        return A.no_store(linked_order_item_choices(A.text(therapy_type), project_care_field(doc, care_setting)))
    if kind=="order_item":
        from rehab.order_classification import treatment_filters
        fields=("item_name","default_sessions","order_term","disabled")
        if not set(fields).issubset(A.fields("Rehab Order Item",fields)):A.fail("缺少医嘱项目字段权限。",frappe.PermissionError)
        A.require("Rehab Order Item","read")
        rows=A.query("Rehab Order Item",fields=["name",*fields],filters=treatment_filters(),or_filters={"name":["like",A.like(keyword)],"item_name":["like",A.like(keyword)]},limit=50,order_by="item_name")
        return A.no_store([dict(value=r.name,label=r.item_name+" · "+r.name,sessions=r.default_sessions,order_term=r.order_term) for r in rows])
    if kind=="therapy":
        from rehab.charge_order_item import validate_selection
        from rehab.order_classification import assert_treatment
        assert_treatment(validate_selection(A.text(order_item)))
        from rehab.therapy_catalog import get_treatments
        data=get_treatments(order_item=order_item,keyword=keyword,page_size=100,disabled=0,care_setting="Inpatient" if doc.doctype==V.IP else "Outpatient")
        return A.no_store([dict(value=r["name"],label=r.get("rehab_display_label") or r.get("therapy_type") or r["name"],duration=r.get("default_duration")) for r in data["data"] if r.get("enabled")])
    if kind=="template":
        from rehab.assessment_profile_sources import source as template_source,resolved_snapshot
        fields=("assessment_name",)
        if not set(fields).issubset(A.fields("Patient Assessment Template",fields)):A.fail("缺少量表名称字段权限。",frappe.PermissionError)
        A.require("Patient Assessment Template","read");result=[]
        for row in A.query("Patient Assessment Template",fields=["name",*fields],or_filters={"name":["like",A.like(keyword)],"assessment_name":["like",A.like(keyword)]},limit=50,order_by="name"):
            try:resolved_snapshot(template_source(row.name))
            except frappe.ValidationError:continue
            result.append(dict(value=row.name,label=row.assessment_name or row.name))
        return A.no_store(result)
    if kind == "assessor":
        return A.no_store(_assessors(doc, keyword))
    if kind in ("reviewer","assessment_reviewer"):
        result=[]
        for row in C.directory(doc.company,keyword):
            roles=set(row["roles"])
            if kind in ("reviewer","assessment_reviewer") and (row["value"]==frappe.session.user or "Rehab Clinical Reviewer" not in roles):continue
            if kind=="assessment_reviewer" and "Rehab Physician" not in roles:continue
            if quiet(lambda:S.staff(row["value"], doc.patient, key, doc.company, professional=True)) is None:continue
            if not doctor_account(row["value"], doc.company):continue
            result.append(row)
        return A.no_store(result)
    if kind=="team":
        return A.no_store([dict(value=r.name,label=r.team_name) for r in V.choices("Rehab Therapy Team",("team_name",),{"enabled":1,"company":doc.company,"department":doc.medical_department},keyword)])
    A.fail("选项类型无效。")


def active_policy(doc,items,lock=False):
    """Current-read duplicate policy; hidden documents never become results."""
    field="patient_encounter" if doc.doctype==V.PE else "inpatient_record"
    suffix=" for update" if lock else ""
    orders=frappe.db.sql("select name,modified,therapy_type,rehab_order_item,start_date,end_date from `tabRehab Order` where patient=%s and company=%s and "+field+"=%s and status in ('Pending Review','Awaiting Signature','Authorized') limit 201"+suffix,(doc.patient,doc.company,doc.name),as_dict=True)
    requests=frappe.db.sql("select name,modified,content_json from `tabRehab Clinical Workspace` where patient=%s and company=%s and encounter_key=%s and kind='AssessmentOrder' and status='Pending Review' limit 201"+suffix,(doc.patient,doc.company,current_context(doc)["key"]),as_dict=True)
    if max(len(orders),len(requests))>200:A.fail("本次就诊未结医嘱过多，请先核对现有记录。")
    from rehab.assessment_routing import waiting
    requests=list(requests)+list(waiting(doc.patient,current_context(doc)["key"],lock))
    relevant={};seen=set()
    for item in items:
        if item["kind"]=="Assessment":
            key=(item.get("template"),item.get("stage"))
            if key in seen:A.fail("同一清单不能重复开立相同阶段、相同量表的评估。")
            seen.add(key)
            for row in requests:
                old=json.loads(row.content_json).get("item",{})
                if (old.get("template"),old.get("stage"))==key:A.fail("本次就诊已有同阶段、同量表的评估医嘱待确认，请先核对现有申请。")
        else:
            for row in orders:
                # The batch preview separately checks the source and the non-overlapping
                # effective dates. Other active orders still require an overlap basis.
                ref = item.get("continuation")
                if isinstance(ref, dict) and row.name == ref.get("source"):
                    continue
                if (row.therapy_type,row.rehab_order_item)!=(item.get("therapy_type"),item.get("order_item")):continue
                if row.start_date and item.get("end_date") and getdate(row.start_date)>getdate(item["end_date"]):continue
                if row.end_date and item.get("start_date") and getdate(row.end_date)<getdate(item["start_date"]):continue
                relevant[row.name]=str(row.modified)
                if not item.get("overlap_reason") and not item.get("reuse_order"):A.fail("本次就诊已有相同项目的未结医嘱，请核对并填写仍需新开的临床依据。")
    return sorted(relevant.items())


def validate_items(items,doc,complete=False,lock=False):
    if not isinstance(items,list) or not 1<=len(items)<=30:A.fail("每份待开清单须包含1至30条医嘱。")
    for item in items:
        if not isinstance(item,dict) or item.get("kind") not in KINDS:A.fail("医嘱类型无效。")
        if item["kind"]=="Treatment":
            A.require("Rehab Order","create")
            writable=set(A.fields("Rehab Order",NATIVE_FIELDS,"write"))
            required={"patient","company","clinical_department","therapy_type","rehab_order_item","sessions_planned","start_date","end_date","frequency","clinical_notes","clinical_reviewer","order_term"}
            if not required.issubset(writable):A.fail("缺少开立医嘱所需字段的写入权限。",frappe.PermissionError)
            from rehab.charge_order_item import validate_legacy_selection
            if not item.get("therapy_type"):A.fail("请先选择治疗项目。")
            if not item.get("order_item"):A.fail("请选择该治疗项目关联的医嘱项目。")
            from rehab.order_classification import assert_treatment
            assert_treatment(validate_legacy_selection(item["order_item"],item["therapy_type"],doc.company))
        elif not A.can("Rehab Assessment Task","read"):A.fail("缺少评估任务读取权限。",frappe.PermissionError)
        O.validate_item(item,doc.patient,current_context(doc)["key"],doc.company,complete)
    return active_policy(doc,items,lock) if complete else []


def draft(name,modified=None,write=False):
    item=S.read(A.text(name),lock=write,kind="OrderDraft")
    if not author_allowed(item):A.fail("只能维护本人的医嘱草稿。",frappe.PermissionError)
    if write or modified is not None:A.version(item,A.text(modified))
    if write and item.status!="Draft":A.fail("本草稿已经提交，请刷新医嘱列表。")
    return item


@business_whitelist(methods=["POST"])
@atomic
def save_draft(data):
    clinician();data=A.payload(data,{"key","source_modified","name","modified","items","request_id"})
    from rehab.patient_v7_policy import request_id
    data["request_id"]=S.rule(request_id,data.get("request_id"))
    prior=frappe.db.get_value(S.OP,{"actor":frappe.session.user,"request_id":data["request_id"]},["name","request_digest"],as_dict=True)
    if prior:
        receipt=C.receipt(data["request_id"]);saved=S.read(receipt["name"],kind="OrderDraft")
        old_content=json.loads(saved.content_json)
        content=dict(title="医生工作站 · "+saved.patient,items=data.get("items"))
        for field in ("previous_order","reason","native_draft","native_draft_modified","previous_assessment_order"):
            if old_content.get(field):content[field]=old_content[field]
        payload=dict(name=data.get("name"),expected_modified=data.get("modified"),patient=saved.patient,encounter=data.get("key"),content=content)
        if saved.encounter_key!=data.get("key") or prior.request_digest!=digest(["order_save",payload]):A.fail("同一请求号不能保存不同内容。")
        return A.no_store(dict(name=saved.name,modified=str(saved.modified),items=old_content["items"],status=saved.status,request_id=data["request_id"]))
    content=dict(title="医生工作站 · ",items=data.get("items"))
    doc=source(data.get("key"),A.text(data.get("source_modified")),True,True)
    content["title"]+=doc.patient
    if data.get("name"):
        old=draft(data["name"],data.get("modified"),True)
        if (old.patient,old.encounter_key)!=(doc.patient,data["key"]):A.fail("草稿不能改换患者或就诊。")
        old_content=json.loads(old.content_json)
        for field in ("previous_order","reason","native_draft","native_draft_modified","previous_assessment_order"):
            if old_content.get(field):content[field]=old_content[field]
    validate_items(data.get("items"),doc)
    payload=dict(name=data.get("name"),expected_modified=data.get("modified"),patient=doc.patient,encounter=data["key"],content=content)
    if prior and prior.request_digest!=digest(["order_save",payload]):A.fail("同一请求号不能保存不同内容。")
    result=C.command("order_save",data.get("request_id"),payload)
    saved=S.read(result["name"])
    return A.no_store(dict(name=saved.name,modified=str(saved.modified),items=json.loads(saved.content_json)["items"],status=saved.status,request_id=data["request_id"]))


@business_whitelist(methods=["POST"])
@atomic
def edit_original(data):
    clinician();data=A.payload(data,{"name","doctype","modified","request_id","reason"})
    doc,row,key=read_record(data.get("name"),data.get("doctype"));A.version(doc,data.get("modified"))
    if not row.get("can_edit"):A.fail("当前医嘱不能建立编辑草稿。",frappe.PermissionError)
    if doc.doctype=="Rehab Order" and doc.status=="Rejected":
        item=dict(kind="Treatment",care_setting=doc.care_setting,therapy_type=doc.therapy_type,order_item=doc.get("rehab_order_item"),sessions=doc.sessions_planned,start_date=str(doc.start_date or ""),end_date=str(doc.end_date or ""),order_term=doc.order_term,team="",clinical_reviewer=doc.clinical_reviewer,notes=doc.clinical_notes or "",prescription=json.loads(doc.prescription_json) if doc.prescription_json else {},execution_role="Rehab Therapist")
        result=C.command("order_save",data.get("request_id"),dict(patient=doc.patient,encounter=key,content=dict(title="退回医嘱补充",items=[item],previous_order=doc.name,reason=S.rule(S.text,data.get("reason"),"修订原因",True,2000))))
    else:result=C.command("order_edit_original" if doc.doctype=="Rehab Order" else "order_revise",data.get("request_id"),dict(name=doc.name,expected_modified=str(doc.modified)))
    saved=S.read(result["name"])
    return A.no_store(dict(name=saved.name,modified=str(saved.modified),items=json.loads(saved.content_json)["items"],status=saved.status))


def versions(doc,items):
    refs=[(doc.doctype,doc.name),("Patient",doc.patient)]
    refs.extend(("Healthcare Practitioner",r.name) for r in identities())
    for item in items:
        if item["kind"]=="Treatment":refs.extend((("Rehab Order Item",item["order_item"]),("Therapy Type",item["therapy_type"])))
        else:refs.append(("Patient Assessment Template",item.get("template")))
    return [(dt,name,str(frappe.db.get_value(dt,name,"modified"))) for dt,name in refs if name]


def cache_preview(action,payload,source_doc,fingerprint,summary):
    token=str(uuid4());key="rehab-doctor-preview:"+token
    frappe.cache.set_value(key,dict(actor=frappe.session.user,sid=frappe.session.sid,action=action,payload=payload,source=current_context(source_doc),fingerprint=fingerprint),expires_in_sec=300)
    return dict(token=token,action=action,summary=summary,expires_in_seconds=300,notice="请核对患者、本次就诊及逐项内容；提交不会直接产生治疗执行或收费。")


@business_whitelist(methods=["POST"])
def preview_submit(data):
    clinician();data=A.payload(data,{"name","modified"});item=draft(data.get("name"),data.get("modified"),True)
    doc=source(item.encounter_key,active=True);items=json.loads(item.content_json)["items"];policy=validate_items(items,doc,True)
    with O.workstation_issuance():
        plan=O.duplicate_preview(dict(name=item.name,expected_modified=str(item.modified)))
    stamp=digest([plan["token"],versions(doc,items),policy])
    return A.no_store(cache_preview("submit",dict(name=item.name,expected_modified=str(item.modified),token=plan["token"]),doc,stamp,dict(patient_name=frappe.db.get_value("Patient",doc.patient,"patient_name"),key=item.encounter_key,rows=plan["rows"],new_count=plan["new_count"])))


def read_record(name,doctype,lock=False):
    if doctype=="Rehab Order":
        doc=A.checked(doctype,name,lock=lock);row=native_row(doc)
        key=("ip:"+doc.inpatient_record) if doc.inpatient_record else ("pe:"+doc.patient_encounter) if doc.patient_encounter else ""
        add_stop_states(source(key), [row])
        return doc,row,key
    if doctype!=S.RECORD:A.fail("医嘱来源无效。")
    doc=S.read(A.text(name),lock=lock)
    if doc.kind not in ("OrderDraft","AssessmentOrder"):A.fail("该记录不是医嘱。")
    return doc,workspace_row(doc),doc.encounter_key


def order_opening_sources(order, key):
    candidates = frappe.get_all(
        S.RECORD,
        filters={
            "kind": "OrderDraft", "patient": order.patient, "company": order.company,
            "encounter_key": key, "status": ["in", SUBMITTED_ORDER_DRAFTS],
            "content_json": ["like", f"%{order.name}%"],
        },
        pluck="name", order_by="creation desc",
    )
    sources = []
    for name in candidates:
        draft = quiet(lambda: S.read(name, kind="OrderDraft"))
        if not draft:
            continue
        content = json.loads(draft.content_json)
        positions = [i for i, target in treatment_order_links(content).items() if target == order.name]
        if not positions:
            continue
        from rehab.plan_execution import opening_reference

        plans = []
        for index in positions:
            ref = quiet(lambda: opening_reference(order, key, content["items"][index]), validation=True)
            if ref:
                plans.append(ref)
        sources.append(dict(name=draft.name, doctype=S.RECORD, creation=str(draft.creation),
                            positions=[i + 1 for i in positions], plans=plans))
    return sources


@business_whitelist(allow_guest=True, methods=["GET"])
def get_order(name,doctype):
    access();doc,row,key=read_record(name,doctype);source(key)
    if doctype==S.RECORD:
        if doc.kind=="OrderDraft" and doc.status=="Draft" and doc.author!=frappe.session.user:A.fail("草稿仅本人可读。",frappe.PermissionError)
        events=[]
        for version in C.history(doc.name)["versions"]:
            for event in version["events"]:events.append(dict(name=event["name"],actor=event.get("actor_name") or event.get("actor"),action=event["action"],event_time=event["creation"],comment=event.get("note")))
        tasks=assessment_tasks(doc)["tasks"] if doc.kind=="AssessmentOrder" else []
        return A.no_store(dict(row=row,content=json.loads(doc.content_json),events=events,tasks=tasks))
    fields=set(A.fields("Rehab Order",NATIVE_FIELDS))
    values={k:doc.get(k) for k in fields};values["prescription_json"]=json.loads(doc.prescription_json) if doc.prescription_json else None
    tasks=[]
    if A.can("Rehab Treatment Task","read"):
        for r in A.query("Rehab Treatment Task",fields=["name"],filters={"rehab_order":doc.name},limit=101,order_by="creation desc"):
            task=quiet(lambda:A.checked("Rehab Treatment Task",r.name))
            if task:tasks.append({k:task.get(k) for k in ["name",*A.fields("Rehab Treatment Task",("status","starts_at","ends_at","assigned_to"))]})
    events=[]
    if A.can("Rehab Order Event","read"):
        readable=A.fields("Rehab Order Event",("actor","action","event_time","comment","from_status","to_status"))
        events=A.query("Rehab Order Event",fields=["name",*readable],filters={"rehab_order":doc.name},limit=100,order_by="creation desc")
    return A.no_store(S.plain(dict(
        row=row, content=values, tasks=tasks, events=events,
        opening_sources=order_opening_sources(doc, key),
    )))


def assessment_tasks(doc,lock=False):
    from rehab.assessment_api import _read_task,_public_task,_capabilities
    operations=frappe.db.sql("select request_id,refs_json from `tabRehab Clinical Workspace Operation` where target=%s and actor=%s and action in ('order_review','order_issue') limit 2"+(" for update" if lock else ""),(doc.name,doc.reviewer),as_dict=True)
    if len(operations)>1:A.fail("评估确认凭据不唯一，请先核对原始医嘱。")
    from rehab.assessment_routing import receipt
    routed=receipt(doc.name,lock) if json.loads(doc.content_json)["item"].get("route_department") else None
    if routed:
        operations=[frappe._dict(request_id=routed.request_id,refs_json=json.dumps([dict(kind="assessment",name=json.loads(routed.extra_json)["task"])]))]
    result=dict(tasks=[],affected=[],retained_count=0,shared_count=0)
    if not routed and doc.status=="Effective" and json.loads(doc.content_json)["item"].get("route_department"):
        result["awaiting_department"]=True
    for operation in operations:
        for ref in json.loads(operation.refs_json):
            if ref.get("kind")!="assessment":continue
            task=_read_task(ref["name"],lock=lock)
            key="ip:"+task.inpatient_record if task.inpatient_record else "pe:"+task.patient_encounter if task.patient_encounter else ""
            if (task.patient,task.company,key)!=(doc.patient,doc.company,doc.encounter_key):A.fail("评估执行来源与医嘱不一致。")
            owned=task.assigned_by==doc.reviewer and task.request_key==digest(dict(actor=doc.reviewer,request_id=operation.request_id))
            if routed:
                owned=task.assigned_by==routed.actor and task.request_key==routed.request_id
            item=dict(name=task.name,modified=str(task.modified),status=task.status,due_date=str(task.due_date),can_cancel=_capabilities(task)["can_cancel"],owned=owned)
            if task.status in ("Assigned","In Progress") and not task.docstatus and owned:result["affected"].append(item)
            elif owned:result["retained_count"]+=1
            else:result["shared_count"]+=1
            result["tasks"].append(_public_task(task))
    return S.plain(result)


@business_whitelist(methods=["POST"])
def preview_action(data):
    access();data=A.payload(data,{"name","doctype","modified","action","reason","decision","effective_at"})
    doc,row,key=read_record(data.get("name"),data.get("doctype"));A.version(doc,data.get("modified"));visit=source(key)
    if not identities():A.fail("临床操作须由已关联的启用医生本人办理。",frappe.PermissionError)
    action=data.get("action");plan={};payload=dict(name=doc.name,expected_modified=str(doc.modified))
    if action=="review":
        if not row.get("can_review"):A.fail("当前账号不是本医嘱指定的确认医生。",frappe.PermissionError)
        payload.update(decision=data.get("decision"),note=S.rule(S.text,data.get("reason",""),"审核意见",data.get("decision")!="accept",2000))
        if payload["decision"] not in ("accept","reject"):A.fail("确认结论无效。")
        if doc.doctype==S.RECORD and payload["decision"]=="accept":
            plan=O.preview("assessment_confirmation",payload);payload["token"]=plan["token"]
    elif action=="cancel":
        if not row.get("can_cancel"):A.fail("当前状态或开立人身份不允许撤销。",frappe.PermissionError)
        payload["reason"]=S.rule(S.text,data.get("reason"),"撤销原因",True,2000)
    elif action=="stop":
        if row.get("stop_state"):A.fail("该医嘱已有停止登记，请刷新查看生效时间。")
        if not row.get("can_stop"):A.fail("当前账号不能停止该医嘱。",frappe.PermissionError)
        payload["reason"]=S.rule(S.text,data.get("reason"),"停止原因",True,2000)
        if doc.doctype==S.RECORD:
            plan=assessment_tasks(doc)
            if not plan["affected"] and not plan.get("awaiting_department"):A.fail("本医嘱已无可停止的未完成评估；已完成及引用的其他任务保留。")
            if any(not t["can_cancel"] for t in plan["affected"]):A.fail("当前账号没有取消原评估派工的权限。",frappe.PermissionError)
        else:
            payload.update(evidence=payload["reason"],effective_at=data.get("effective_at"))
            plan=O.preview("stop",payload);payload["token"]=plan["token"]
            if plan["in_progress"]:A.fail("仍有执行中治疗，请先完成安全交接。")
    else:A.fail("医嘱操作无效。")
    payload["source_doctype"]=doc.doctype
    public_plan={}
    if "affected" in plan:public_plan["affected"]=[{k:r.get(k) for k in ("name","status","starts_at","ends_at","due_date")} for r in plan["affected"]]
    if doc.doctype==S.RECORD and action=="stop":public_plan.update(kind="Assessment",retained_count=plan["retained_count"],shared_count=plan["shared_count"])
    if plan.get("awaiting_department"):
        public_plan["awaiting_department"]=True
    if plan.get("plan"):
        if plan["plan"].get("department") and not plan["plan"].get("missing") and not plan["plan"].get("existing"):
            public_plan["route_department"]=plan["plan"]["department"]
        public_plan.update(existing=plan["plan"]["existing"],missing=plan["plan"]["missing"])
    summary = dict(row=row, plan=public_plan, reason=data.get("reason"), decision=data.get("decision"),
                   effective_at=data.get("effective_at"))
    preview = cache_preview(action,payload,visit,digest([str(doc.modified),plan]),summary)
    return A.no_store(preview)


@business_whitelist(methods=["POST"])
@atomic
def confirm(data):
    access();data=A.payload(data,{"token","request_id"});token=A.text(data.get("token"));stored=frappe.cache.get_value("rehab-doctor-preview:"+token)
    if not stored or stored["actor"]!=frappe.session.user or stored["sid"]!=frappe.session.sid:A.fail("预览已过期或不属于当前登录，请重新核对。")
    from rehab.protocol_api import actor_lock
    actor_lock()
    # Replay is checked before source/version comparisons, so a lost successful
    # response cannot cause a second order or fail merely because it committed.
    from rehab.patient_v7_policy import request_id
    data["request_id"]=S.rule(request_id,data.get("request_id"))
    prior=frappe.db.get_value(S.OP,{"actor":frappe.session.user,"request_id":data.get("request_id")},["name","action","request_digest"],as_dict=True)
    if prior:
        expected=stored["payload"]["name"];prior_payload=dict(stored["payload"]);prior_payload.pop("source_doctype",None)
        expected_action="order_"+stored["action"]
        if prior.action!=expected_action or prior.request_digest!=digest([expected_action,prior_payload]):A.fail("该请求编号已用于不同的医嘱办理。")
        receipt=C.receipt(data["request_id"])
        if receipt.get("name")!=expected:A.fail("请求号已被其他办理使用。")
        return A.no_store(receipt)
    if not identities():A.fail("当前医生账号关联已变化，请重新登录核对。",frappe.PermissionError)
    visit=source(stored["source"]["key"],stored["source"]["modified"],active=stored["action"]=="submit",lock=True)
    frappe.db.sql("select name from tabPatient where name=%s for update",visit.patient)
    payload=dict(stored["payload"]);action=stored["action"]
    if action=="submit":
        clinician();item=draft(payload["name"],payload["expected_modified"],True);items=json.loads(item.content_json)["items"];policy=validate_items(items,visit,True,True)
        with O.workstation_issuance():
            plan=O.duplicate_preview(payload,lock=True)
            if digest([plan["token"],versions(visit,items),policy])!=stored["fingerprint"]:A.fail("医嘱、复核规则、来源、目录或重复记录已变化，请重新预览。")
            result=C.command("order_submit",data["request_id"],payload)
    else:
        dt=payload.pop("source_doctype");doc,row,key=read_record(payload["name"],dt,True);A.version(doc,payload["expected_modified"])
        # Re-run all capability and downstream version checks under the locks.
        if action=="review" and not row.get("can_review"):A.fail("临床确认授权已变化。",frappe.PermissionError)
        if action=="cancel" and not row.get("can_cancel"):A.fail("撤销授权已变化。",frappe.PermissionError)
        if action=="stop" and row.get("stop_state"):A.fail("该医嘱已有停止登记，请刷新查看生效时间。")
        if action=="stop" and not row.get("can_stop"):A.fail("停止授权已变化。",frappe.PermissionError)
        if action in ("cancel","stop") and dt==S.RECORD and doc.kind=="AssessmentOrder":
            cancelled=[]
            if action=="stop":
                from rehab.assessment_api import cancel_task
                plan=assessment_tasks(doc,True)
                if digest([str(doc.modified),plan])!=stored["fingerprint"]:A.fail("评估任务已变化，请重新核对停止范围。")
                for task in plan["affected"]:
                    if not task["can_cancel"]:A.fail("原评估派工取消权限已变化。",frappe.PermissionError)
                    cancel_task(task["name"],payload["reason"],task["modified"]);cancelled.append(task["name"])
            with __import__('rehab.clinical_v8_models',fromlist=['controlled']).controlled():
                doc.status="Cancelled";S.save(doc,"Assessment Order Stopped" if action=="stop" else "Assessment Order Cancelled",payload["reason"])
            # The confirmation branch creates tasks only after clinical review;
            # cancelling a pending request cannot cancel or alter any task.
            result=dict(name=doc.name,status=doc.status,cancelled_tasks=cancelled,message="已停止原医嘱的未完成评估，保留已完成结果及引用的其他任务。" if action=="stop" else "评估申请已撤销。")
            from rehab.patient_portal_rules import canonical
            from rehab.clinical_v8_models import controlled
            with controlled():frappe.get_doc(dict(doctype=S.OP,actor=frappe.session.user,request_id=data["request_id"],action="order_"+action,request_digest=digest(["order_"+action,payload]),target=doc.name,patient=doc.patient,encounter_key=key,refs_json=canonical(S.refs_for(doc)+[dict(kind="assessment",name=n) for n in cancelled]),receipt_json=canonical(result),extra_json="{}")).insert(ignore_permissions=True)
        else:
            if action=="review" and dt==S.RECORD and payload["decision"]=="accept":
                plan=O.preview("assessment_confirmation",payload)
                if digest([str(doc.modified),plan])!=stored["fingerprint"]:A.fail("评估量表或待办已变化，请重新预览。")
            if action=="stop":
                plan=O.preview("stop",payload)
                if digest([str(doc.modified),plan])!=stored["fingerprint"]:A.fail("停止范围已变化，请重新预览。")
            result=C.command("order_"+action,data["request_id"],payload)
    return A.no_store(result)


@business_whitelist(allow_guest=True, methods=["GET"])
def get_receipt(request_id):
    access();return A.no_store(C.receipt(request_id))


@business_whitelist(allow_guest=True, methods=["GET"])
def get_assessment(name):
    access()
    from rehab.assessment_api import _read_task,_public_task
    task=_read_task(A.text(name));return A.no_store(dict(task=_public_task(task)))
