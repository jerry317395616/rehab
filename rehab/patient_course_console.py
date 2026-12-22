"""Physician workspace for visit-scoped rehabilitation episodes and native therapy plans."""
import json
from contextvars import ContextVar

import frappe
from frappe.utils import getdate

from rehab import charge_access as access
from rehab import clinical_v8_api as clinical
from rehab import clinical_v8_store as store
from rehab import doctor_workstation as doctors
from rehab import patient_episode_api as episodes
from rehab.protocol_api import actor_lock, request_key, version
from rehab.screening_api import atomic
from rehab.state import authorization_error
from rehab.treatment_hold_api import order_stopped

PLAN = "Therapy Plan"
ORDER = "Rehab Order"
_plan_insert = ContextVar("rehab_clinical_plan_insert", default=None)


def creating_plan(user, plan):
    """Only the exact document prepared during the checked course operation is eligible."""
    context = _plan_insert.get()
    return bool(context and context[0] == user and context[1] is plan)


def _plan_permissions(editable):
    required = ["read", "create"]
    if frappe.get_meta(PLAN).is_submittable:
        required.append("submit")
    missing = [right for right in required if not access.can(PLAN, right)]
    return dict(
        can_read_plan="read" not in missing,
        can_create_plan=bool(editable and not missing),
        plan_missing_permissions=missing if editable else [],
    )


def _visit(patient, encounter_key, write=False):
    doctors.access()
    if write:
        doctors.clinician()
    visit = doctors.source(encounter_key, active=write)
    if visit.patient != patient:
        store.deny()
    return visit


def _active_episode(patient, encounter_key, name):
    episode, _, _ = episodes.read_episode(access.text(name), lock=True)
    if (episode.patient, episode.encounter_key) != (patient, encounter_key):
        store.deny()
    if episode.status != "Active":
        frappe.throw("该疗程已结束。")
    return episode


def _visit_filters(visit):
    source_field = "patient_encounter" if visit.doctype == "Patient Encounter" else "inpatient_record"
    return {"patient": visit.patient, "company": visit.company, source_field: visit.name}


def _orders(visit, course_names):
    needed = ("therapy_type", "sessions_planned", "start_date", "end_date", "status")
    if not access.can(ORDER, "read") or not set(needed).issubset(access.fields(ORDER, needed)):
        return []
    orders = access.query(ORDER, filters={**_visit_filters(visit), "status": "Authorized"},
                          fields=["name", "modified", *needed], order_by="creation desc", limit=201)
    if len(orders) > 200:
        frappe.throw("该次就诊的已确认医嘱超过 200 条，请先核对就诊来源。")
    if not orders:
        return []
    names = [order.name for order in orders]
    links = frappe.get_all(episodes.LINK, filters={"episode": ["in", course_names], "status": "Active",
        "section": "orders", "source_name": ["in", names]}, fields=["episode", "source_name"]) if course_names else []
    by_order = {link.source_name: link.episode for link in links}
    plans = []
    if access.can(PLAN, "read") and "rehab_order" in access.fields(PLAN, ("rehab_order",)):
        plans = access.query(PLAN, filters={"rehab_order": ["in", names], "patient": visit.patient,
            "company": visit.company, "status": ["!=", "Cancelled"], "docstatus": ["<", 2]},
            fields=["name", "rehab_order"], limit=None)
    result = []
    for order in orders:
        result.append(dict(name=order.name, modified=str(order.modified), therapy=order.therapy_type,
            sessions=order.sessions_planned, starts_on=order.start_date, ends_on=order.end_date,
            episode=by_order.get(order.name), plans=[p.name for p in plans if p.rehab_order == order.name]))
    doctors.add_stop_states(visit, result)
    return result


@frappe.whitelist(methods=["GET"])
def workspace(patient, encounter_key):
    visit = _visit(patient, encounter_key)
    courses = episodes.list_episodes(patient, encounter_key)["episodes"]
    editable = bool(store.doctor() and doctors.quiet(lambda: doctors.source(encounter_key, active=True), validation=True))
    teams = [dict(value=t.name, label=t.team_name) for t in doctors.V.choices("Rehab Therapy Team", ("team_name",),
        {"company": visit.company, "department": visit.medical_department, "enabled": 1}, limit=None)] if editable else []
    goals = []
    for name in frappe.get_all(store.RECORD, filters={"kind":"Goal", "patient":patient, "encounter_key":encounter_key,
            "company":visit.company, "status":["!=", "Superseded"]}, pluck="name", order_by="modified desc", limit_page_length=0):
        doc = doctors.quiet(lambda: store.read(name, kind="Goal"))
        if doc:
            content = json.loads(doc.content_json)
            problem = content.get("initial_problem")
            if problem and not doctors.quiet(
                lambda: store.evidence(
                    dict(doctype="Rehab Assessment Task", name=content["baseline"]), patient, encounter_key
                ), validation=True
            ):
                problem = None
            from rehab.goal_followup import project
            goals.append(dict(name=doc.name, title=doc.title, episode=doc.patient_episode,
                              **project(doc,content),
                              goal_type=content.get("goal_type"),parent=content.get("parent"),
                              baseline_observation=content.get("baseline_observation"),method=content.get("method"),
                              initial_problem={k: problem[k] for k in ("scale", "score", "title", "rehab_diagnosis",
                                               "diagnosis_code", "domain", "severity", "priority")
                                               if k in problem} if problem else None,
                              target=content.get("target"), due_on=content.get("due_on")))
    from frappe.utils import today
    return access.no_store(dict(today=today(),episodes=courses, orders=_orders(visit, [e["name"] for e in courses]),
        goals=goals, teams=teams, editable=editable, **_plan_permissions(editable)))


@frappe.whitelist(methods=["GET"])
def baselines(patient, encounter_key):
    visit = _visit(patient, encounter_key, write=True)
    result = []
    for row in doctors.V.choices("Rehab Assessment Task", ("assessment_template",),
            {**_visit_filters(visit), "status": "Completed", "docstatus": 1}, limit=None):
        reference = dict(doctype="Rehab Assessment Task", name=row.name)
        if doctors.quiet(lambda: store.evidence(reference, patient, encounter_key), validation=True):
            result.append(dict(value=row.name, label=f"{row.assessment_template} · {row.name}"))
    return access.no_store(result)


def _closed_source(name, visit, *, lock=False):
    previous, person, _ = episodes.read_episode(name, lock=lock)
    if (previous.patient, previous.company) != (visit.patient, visit.company):
        store.deny()
    episodes.visit(person, previous.encounter_key, visit.company, native=True)
    if previous.status != "Closed" or not previous.closed_at:
        frappe.throw("请先完成原疗程结案，再建立下一疗程。")
    return previous


def _continuation_visit(patient, encounter_key):
    visit = _visit(patient, encounter_key, write=True)
    episodes.require_manage()
    if not store.doctor() or not doctors.identities(visit.company):
        store.deny()
    return visit


def can_continue(row):
    """Check the current visit without disclosing a successor at a different visit."""
    if row.status != "Closed" or not row.closed_at:
        return False
    visit = _continuation_visit(row.patient, row.encounter_key)
    _closed_source(row.name, visit)
    return not frappe.db.exists(episodes.EPISODE, {"predecessor": row.name}) and not frappe.db.exists(
        episodes.EPISODE, {"patient": row.patient, "encounter_key": row.encounter_key, "status": "Active"}
    )


@frappe.whitelist(methods=["GET"])
def predecessors(patient, encounter_key):
    visit = _continuation_visit(patient, encounter_key)
    if frappe.db.exists(episodes.EPISODE, {"patient": patient, "encounter_key": encounter_key, "status": "Active"}):
        frappe.throw("本次就诊已有进行中的疗程，请选择已有疗程。")
    rows = frappe.get_all(
        episodes.EPISODE, filters={"patient": patient, "company": visit.company, "status": "Closed"},
        fields=["name", "predecessor"], order_by="closed_at desc, name desc", limit_page_length=episodes.MAX+1,
    )
    if len(rows) > episodes.MAX:
        frappe.throw("历史疗程过多，请联系管理员核对。")
    linked = {r.predecessor for r in rows if r.predecessor}
    linked.update(frappe.get_all(
        episodes.EPISODE, filters={"patient": patient, "company": visit.company, "status": "Active"},
        pluck="predecessor", limit_page_length=0,
    ))
    choices = []
    for item in rows:
        if item.name in linked:
            continue
        prior = doctors.quiet(lambda: _closed_source(item.name, visit), validation=True)
        if prior:
            choices.append(episodes.public(prior, ("name", "title", "encounter_key", "closed_at", "modified")))
    return access.no_store(dict(patient=patient, encounter_key=encounter_key, rows=choices))


def _predecessor(value, key):
    fields = {"predecessor", "previous_modified", "confirmed"}
    if not fields.intersection(value):
        return None
    if not value.get("predecessor") or value.get("confirmed") is not True:
        frappe.throw("请核对上一疗程和本次就诊，并确认建立下一疗程。")
    visit = _continuation_visit(value["patient"], value["encounter_key"])
    prior = _closed_source(access.text(value["predecessor"]), visit, lock=True)
    version(prior, value.get("previous_modified"))
    if not value.get("starts_on") or getdate(value["starts_on"]) < getdate(prior.closed_at):
        frappe.throw("下一疗程开始日期不能早于原疗程结案日。")
    successors = frappe.db.sql(
        "select request_key from `tabRehab Patient Episode` where predecessor=%s for update", (prior.name,)
    )
    if any(row[0] != key for row in successors):
        frappe.throw("该疗程已建立下一疗程，请刷新后核对。")
    return prior.name


@frappe.whitelist(methods=["POST"])
@atomic
def create(data):
    value = access.payload(data, ("patient","encounter_key","request","title","team","starts_on","ends_on","indication",
                                  "predecessor","previous_modified","confirmed"))
    visit = _visit(value["patient"], value["encounter_key"], write=True)
    team = access.checked("Rehab Therapy Team", value["team"])
    if team.department != visit.medical_department:
        frappe.throw("请选择本次就诊科室的治疗组。")
    actor_lock()
    frappe.db.sql("select name from tabPatient where name=%s for update nowait", (visit.patient,))
    key = request_key("patient_episode_create", value["request"])
    active = frappe.db.sql("""select request_key from `tabRehab Patient Episode`
        where patient=%s and encounter_key=%s and status='Active' for update""", (visit.patient, value["encounter_key"]))
    if any(row[0] != key for row in active):
        frappe.throw("本次就诊已有进行中的疗程，请选择已有疗程。")
    predecessor = _predecessor(value, key)
    return episodes.create_episode(value["patient"], value["encounter_key"], value["title"], value["request"],
        predecessor=predecessor, responsible_team=team.name, responsible_physician=frappe.session.user, starts_on=value["starts_on"],
        ends_on=value["ends_on"], indication=value["indication"])["episode"]


@frappe.whitelist(methods=["POST"])
@atomic
def save_goal(data):
    value = access.payload(data, ("patient","encounter_key","episode","request","goal"))
    _visit(value["patient"], value["encounter_key"], write=True)
    content = access.payload(value["goal"], ("title","goal_type","description","baseline","method","due_on",
                                             "baseline_observation","target","initial_problem","parent","metric"))
    content = dict(content, responsible=frappe.session.user)
    return clinical.command("goal_save", value["request"], dict(patient=value["patient"],
        encounter=value["encounter_key"], episode=access.text(value["episode"]), content=content))


def _execution_plan(order, practitioner):
    # Use a locking read for the order's existing plans, even when a prior
    # consistent read in this transaction predates another doctor's commit.
    existing = frappe.db.sql("""select name from `tabTherapy Plan`
        where rehab_order=%s and docstatus<2 and coalesce(status,'')!='Cancelled' for update""", (order.name,))
    if len(existing) > 1:
        frappe.throw("该医嘱已有多份治疗计划，请先核对已有计划。")
    required_state = int(bool(frappe.get_meta(PLAN).is_submittable))
    if existing:
        plan = access.checked(PLAN, existing[0][0], lock=True)
        if (plan.patient != order.patient or plan.company != order.company or plan.docstatus != required_state
                or not any(r.therapy_type == order.therapy_type and int(r.no_of_sessions or 0) > 0
                           for r in plan.therapy_plan_details)):
            frappe.throw("已有治疗计划的患者、机构、状态或项目与当前医嘱不一致，请先核对。")
        return plan
    plan = frappe.get_doc(dict(doctype=PLAN, patient=order.patient, company=order.company,
        rehab_order=order.name, practitioner=practitioner, start_date=order.start_date,
        therapy_plan_details=[dict(therapy_type=order.therapy_type, no_of_sessions=order.sessions_planned)]))
    token = _plan_insert.set((frappe.session.user, plan))
    try:
        access.require(PLAN, "create", plan)
        plan.insert()
    finally:
        _plan_insert.reset(token)
    if required_state:
        access.require(PLAN, "submit", plan)
        plan.submit()
    return plan


@frappe.whitelist(methods=["POST"])
@atomic
def attach_order(data):
    value = access.payload(data, ("patient", "encounter_key", "episode", "order", "modified", "request"))
    request_key("course_plan", value["request"])
    visit = _visit(value["patient"], value["encounter_key"], write=True)
    actor_lock()
    frappe.db.sql("select name from tabPatient where name=%s for update nowait", (visit.patient,))
    episode = _active_episode(visit.patient, value["encounter_key"], value["episode"])
    episodes.locked_visit(episodes.pc.patient_doc(visit.patient), episode.encounter_key, episode.company)
    order, identity = episodes.source("orders", value["order"], lock=True)
    access.version(order, value["modified"])
    if episodes.checked(episodes.compatibility, episodes.public(episode, ("patient", "company", "encounter_key")), identity) != "Matched":
        frappe.throw("所选医嘱没有明确的本次就诊关联。")
    error = authorization_error(order)
    if error:
        frappe.throw(error)
    if order_stopped(order, lock=True):
        frappe.throw("已停止的医嘱不能制定新的治疗计划。")
    if (episode.starts_on and getdate(order.end_date) < getdate(episode.starts_on)
            or episode.ends_on and getdate(order.start_date) > getdate(episode.ends_on)):
        frappe.throw("医嘱有效期与疗程日期没有重叠。")
    people = doctors.identities(visit.company)
    if len(people) != 1:
        frappe.throw("请核对当前账号唯一且启用的医师档案。")
    access.require(PLAN, "read")
    rows = frappe.db.sql("""select name,episode from `tabRehab Patient Episode Link`
        where section='orders' and source_name=%s and status in ('Active','Pending') for update""", (order.name,), as_dict=True)
    if rows:
        if len(rows) != 1 or rows[0].episode != episode.name:
            frappe.throw("医嘱已有其他疗程关联或待复核来源，请先核对。")
        link, _, _ = episodes.read_link(rows[0].name, episode, lock=True)
        if link.status != "Active":
            frappe.throw("请先完成原有来源关联的复核。")
    else:
        episodes.add_source(episode.name, "orders", order.name, value["request"], confirmed=True)
    plan = _execution_plan(order, people[0].name)
    return dict(name=plan.name, episode=episode.name, order=order.name)
