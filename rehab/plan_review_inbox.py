"""First outpatient plan review by explicit delegation, outside encounter access.

A clinician sends a specific version. The designated reviewer can only inspect a
projection of that pending version. No visit/assessment ACLs or shares change.
"""

import json

import frappe
from frappe.utils import getdate, now_datetime

from rehab import assessment_api, charge_access as access, clinical_v8_store as store
from rehab import doctor_workstation as station
from rehab.assessment_rules import digest
from rehab.clinical_v8_models import controlled
from rehab.clinical_v8_reports import marker
from rehab.clinical_v8_rules import require_review
from rehab.function_access import GRANT, business_whitelist, company_function
from rehab.patient_episode_rules import EPISODE
from rehab.protocol_api import version

FUNCTION = "Rehab Clinical Reviewer"
PREFIX = "plan-only:"
SUBMIT = "Scoped Plan Submitted"


def _grant(user, company, lock=False):
    if not company or not company_function(FUNCTION, company, user):
        return None
    auth = frappe.db.get_value(
        GRANT,
        dict(account=user, function_key=FUNCTION, enabled=1, grant_company=company),
        ["name", "modified", "valid_until"],
        as_dict=True,
        for_update=lock,
    )
    if (
        auth
        and auth.valid_until
        and getdate(auth.valid_until) >= getdate()
        and "Rehab Physician" in store.V.live_roles(user)
        and station.doctor_account(user, company)
        and store._visible_link("Company", company, user)
    ):
        return auth


def eligible():
    user = frappe.session.user
    if user in ("Guest", "Administrator") or not frappe.db.table_exists(GRANT):
        return False
    company = frappe.db.get_value(
        GRANT, dict(account=user, function_key=FUNCTION, enabled=1), "grant_company"
    )
    return bool(_grant(user, company))


def _supported(plan, value):
    return bool(
        plan.kind == "Plan"
        and plan.revision == 1
        and not plan.previous_record
        and plan.patient_episode
        and plan.encounter_key.startswith("pe:")
        and plan.author == value.get("physician")
        and value.get("goals")
        and value.get("items")
        and all(not row.get("reuse_order") for row in value["items"])
        and not set(value).difference(
            {
                "title",
                "goals",
                "physician",
                "starts_on",
                "ends_on",
                "review_on",
                "clinical_note",
                "items",
                "evaluations",
            }
        )
        and all(set(ref) == {"pathway_assessment"} for ref in value.get("evaluations", []))
    )


def candidate(user, visit, plan):
    return bool(
        user != plan.author
        and plan.author == frappe.session.user
        and visit.doctype == "Patient Encounter"
        and visit.company == plan.company
        and visit.patient == plan.patient
        and plan.encounter_key == "pe:" + visit.name
        and plan.status in ("Draft", "Returned")
        and _supported(plan, json.loads(plan.content_json))
        and frappe.db.get_value("Healthcare Practitioner", visit.practitioner, "user_id")
        == plan.author
        and _grant(user, plan.company)
        and store._visible_link("Patient", plan.patient, user)
    )


def _require(ok):
    if not ok:
        store.deny("本次复核的授权、方案或来源已变化，请刷新后核对。")


def _bound(plan, row):
    return (plan.patient, plan.company, plan.encounter_key) == (
        row.patient,
        row.company,
        row.encounter_key,
    )


def _select(row, fields):
    return {key: row.get(key) for key in fields.split()}


def _basis(plan, user, lock=False):
    """Recheck the same sources at submission, inspection and decision."""
    from rehab.outpatient_queue import check_care
    from rehab.plan_presets import _catalog
    from rehab.plan_schedule import check_line
    from rehab.project_availability import require_active
    from rehab.treatment_execution_role import project_role

    value = json.loads(plan.content_json)
    _require(_supported(plan, value) and digest(value) == plan.content_digest)
    auth = _grant(user, plan.company, lock)
    _require(auth and user != plan.author and store._visible_link("Patient", plan.patient, user))
    visit = frappe.get_doc("Patient Encounter", plan.encounter_key[3:], for_update=lock)
    course = frappe.get_doc(EPISODE, plan.patient_episode, for_update=lock)
    _require(
        (visit.patient, visit.company) == (plan.patient, plan.company)
        and not visit.inpatient_record
        and not visit.emergency_record
        and _bound(plan, course)
        and course.status == "Active"
        and getdate(course.starts_on)
        <= getdate(value["starts_on"])
        <= getdate(value["ends_on"])
        <= getdate(course.ends_on)
    )
    check_care(visit, lock)
    _require(
        station.doctor_account(plan.author, plan.company)
        and "Rehab Physician" in store.V.live_roles(plan.author)
        and frappe.db.get_value("Healthcare Practitioner", visit.practitioner, "user_id")
        == plan.author
        and store._visible_link(visit.doctype, visit.name, plan.author)
    )
    sources = [
        plan.content_digest,
        user,
        auth.name,
        str(auth.modified),
        str(course.modified),
        visit.name,
        visit.practitioner,
        visit.medical_department,
    ]
    goals, reports, items = [], {}, []
    refs = [r["pathway_assessment"] for r in value.get("evaluations", [])]
    for name in sorted(value["goals"]):
        goal = frappe.get_doc(store.RECORD, name, for_update=lock)
        _require(
            goal.kind == "Goal"
            and _bound(plan, goal)
            and goal.status != "Superseded"
            and goal.patient_episode == plan.patient_episode
        )
        data = json.loads(goal.content_json)
        _require(
            data.get("baseline_evidence")
            and data["baseline_evidence"]["name"] == data.get("baseline")
        )
        refs.append(data["baseline_evidence"])
        sources.append([goal.name, str(goal.modified), goal.content_digest])
        goals.append(
            dict(
                name=name,
                **_select(data, "title target due_on baseline baseline_observation method"),
            )
        )
    for ref in refs:
        _require(ref["doctype"] == assessment_api.TASK)
        task = frappe.get_doc(assessment_api.TASK, ref["name"], for_update=lock)
        _require(
            task.status == "Completed"
            and task.docstatus == 1
            and task.stage == "Initial"
            and task.patient == plan.patient
            and task.company == plan.company
            and task.patient_encounter == visit.name
            and not task.inpatient_record
            and str(task.modified) == ref["modified"]
            and marker(task.name, lock)["status"] == "Current"
            and assessment_api.task_permission(task, "read", user=plan.author)
            and frappe.has_permission(assessment_api.TASK, "read", doc=task, user=plan.author)
        )
        reports[task.name] = dict(
            name=task.name,
            title=task.template_name_snapshot,
            score=task.total_score,
            at=str(task.assessed_at),
        )
        sources.append([task.name, str(task.modified)])
    require_active([line["therapy_type"] for line in value["items"]], lock=lock)
    catalog = _catalog(visit)
    for line in value["items"]:
        project = line["therapy_type"]
        team = frappe.get_doc("Rehab Therapy Team", line["team"], for_update=lock)
        _require(
            team.company == plan.company
            and team.enabled
            and team.department == visit.medical_department
            and catalog.get(project, {}).get("duration_defaults")
            and line["responsible_role"] == project_role(project)
        )
        store.rule(check_line, line, catalog[project]["duration_defaults"])
        sources.append(
            [team.name, str(team.modified), project, catalog[project]["duration_defaults"]]
        )
        items.append(
            dict(
                team_name=team.team_name,
                minutes=line["schedule"]["planned_duration"],
                **_select(
                    line,
                    "therapy_type sessions frequency starts_on ends_on review_on purpose resource responsible_role goal_ids",
                ),
            )
        )
    return digest(sources), dict(
        name=plan.name,
        title=plan.title,
        department=visit.medical_department,
        encounter=visit.name,
        company=plan.company,
        revision=plan.revision,
        author=frappe.db.get_value("User", plan.author, "full_name"),
        goals=goals,
        reports=list(reports.values()),
        items=items,
        **_select(value, "starts_on ends_on review_on clinical_note"),
    )


def submit(plan, data):
    # clinical_v8_plans.command already locked the plan and validated its full content.
    from rehab.patient_course_console import _visit

    visit = _visit(plan.patient, plan.encounter_key, write=True)
    user = data["reviewer"][len(PREFIX) :]
    _require(candidate(user, visit, plan))
    version(plan, data["expected_modified"])
    basis, _ = _basis(plan, user, lock=True)
    note = store.rule(store.text, data.get("note") or "", "送审说明", False, 2000)
    plan.reviewer, plan.status, plan.submitted_at = user, "Pending Review", now_datetime()
    store.save(plan, SUBMIT, note, review_basis=basis)


def _submission(plan):
    row = frappe.db.get_value(
        store.EVENT,
        dict(record=plan.name, action=SUBMIT, actor=plan.author),
        ["snapshot_json", "note"],
        order_by="creation desc",
        as_dict=True,
    )
    if row:
        saved = json.loads(row.snapshot_json)
        if (
            saved.get("modified") == str(plan.modified)
            and saved.get("reviewer") == plan.reviewer
            and saved.get("content_digest") == plan.content_digest
            and saved.get("review_basis")
        ):
            return saved["review_basis"], row.note or ""
    return None


def _assigned(name, lock=False):
    station.clinician()
    user = frappe.session.user
    filters = dict(name=store.V.ident(name), kind="Plan", status="Pending Review", reviewer=user)
    _require(frappe.db.exists(store.RECORD, filters))
    plan = frappe.get_doc(store.RECORD, filters["name"], for_update=lock)
    _require(
        plan.kind == "Plan"
        and plan.status == "Pending Review"
        and plan.reviewer == user
        and plan.author != user
    )
    sent = _submission(plan)
    _require(sent)
    basis, packet = _basis(plan, user, lock)
    _require(basis == sent[0])
    return plan, dict(packet, note=sent[1], modified=str(plan.modified))


@business_whitelist(methods=["GET"])
def pending():
    station.clinician()
    user = frappe.session.user
    result = []
    if eligible():
        rows = frappe.get_all(
            store.RECORD,
            filters=dict(kind="Plan", status="Pending Review", reviewer=user),
            fields=[
                "name",
                "author",
                "company",
                "reviewer",
                "modified",
                "content_digest",
                "submitted_at",
            ],
            order_by="submitted_at asc, name asc",
            limit_page_length=0,
        )
        for row in rows:
            if row.author != user and _grant(user, row.company) and _submission(row):
                result.append(
                    dict(
                        name=row.name,
                        company=row.company,
                        submitted=str(row.submitted_at),
                        author=frappe.db.get_value("User", row.author, "full_name"),
                    )
                )
    return access.no_store(result)


@business_whitelist(methods=["GET"])
def detail(name):
    return access.no_store(_assigned(name)[1])


@business_whitelist(methods=["POST"])
def review(data):
    from rehab.clinical_v8_api import command

    fields = access.payload(data, {"name", "modified", "note", "confirmed", "decision", "request"})
    request = fields.pop("request")
    return access.no_store(command("plan_packet_review", request, fields))


def decide(data):
    """Only the named reviewer can write a decision, never a clinical source."""
    plan, _ = _assigned(data["name"], lock=True)
    version(plan, data.get("modified"))
    store.rule(require_review, plan.author, plan.reviewer, frappe.session.user, plan.status)
    decision = data.get("decision")
    _require(decision in ("approve", "return") and data.get("confirmed") is True)
    note = store.rule(store.text, data.get("note"), "复核意见", True, 2000)
    plan.reviewed_at = now_datetime()
    plan.status = "Effective" if decision == "approve" else "Returned"
    if decision == "approve":
        _require(getdate() <= getdate(json.loads(plan.content_json)["ends_on"]))
        plan.effective_at = plan.reviewed_at
    with controlled():
        plan.save(ignore_permissions=True)
    store.log(
        plan,
        "Review Approved" if decision == "approve" else "Review Returned",
        note,
        plan.content_digest,
    )
    # The original actor's receipt carries no clinical payload or visit link.
    return dict(name=plan.name, status=plan.status), [dict(kind="company", name=plan.company)], {}
