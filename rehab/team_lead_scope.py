"""Read scope from a current lead and an explicit native team booking."""
from rehab.function_access import requires_supervision

from contextvars import ContextVar
from functools import wraps

import frappe
from frappe.utils import today

from rehab.assessment_api import _query_for, _visible_link

_planning = ContextVar("rehab_team_lead_planning", default=False)


def planning_read(function):
    @wraps(function)
    def read(*args, **kwargs):
        token = _planning.set(True)
        try:
            return function(*args, **kwargs)
        finally:
            _planning.reset(token)
    return read


def condition(task, user, team_reference=None):
    if not _planning.get() or not frappe.get_meta("Rehab Therapy Team").has_field("team_lead"):
        return "1=0"
    from rehab.staff_project_scope import SCOPE
    if requires_supervision(user):
        return "1=0"
    try:
        departments = _query_for("Medical Department", user)
        companies = _query_for("Company", user)
    except frappe.PermissionError:
        return "1=0"
    actor = frappe.db.escape(user)
    day = frappe.db.escape(today())
    reference = team_reference or f"{task}.therapy_team"
    return f"""EXISTS (
        SELECT 1 FROM `tabRehab Therapy Team` group_lead
        JOIN tabUser lead_account ON lead_account.name=group_lead.team_lead AND lead_account.enabled=1
        WHERE group_lead.name={reference} AND group_lead.team_lead={actor}
          AND group_lead.enabled=1 AND group_lead.company={task}.company
          AND group_lead.company IN ({companies})
          AND group_lead.department={task}.department AND group_lead.department IN ({departments})
          AND NOT EXISTS (
            SELECT 1 FROM `tab{SCOPE}` trainee
            WHERE trainee.company=group_lead.company AND trainee.therapist={actor}
              AND COALESCE(trainee.mentor,'')!=''
          )
          AND EXISTS (
            SELECT 1 FROM `tabRehab Therapy Team Member` lead_member
            WHERE lead_member.parent=group_lead.name AND lead_member.parenttype='Rehab Therapy Team'
              AND lead_member.parentfield='members' AND lead_member.therapist={actor}
              AND lead_member.valid_from<={day}
              AND (lead_member.valid_to IS NULL OR lead_member.valid_to>={day})
          )
    )"""


def leads_group(user):
    return bool(frappe.db.sql(
        "SELECT team.name FROM `tabRehab Therapy Team` team WHERE "
        + condition("team", user, "team.name") + " LIMIT 1",
    ))


def pending_order_names(user, company=None, department=None, patient=None):
    clauses = [condition("rt", user).replace("%", "%%"),
               "o.status IN ('Pending Review','Awaiting Signature','Authorized')"]
    args = []
    for key, value in (("company", company), ("department", department), ("patient", patient)):
        if value:
            clauses.append(f"rt.{key}=%s")
            args.append(value)
    rows = frappe.db.sql(
        """SELECT DISTINCT rt.rehab_order FROM `tabRehab Treatment Task` rt
           JOIN `tabRehab Order` o ON o.name=rt.rehab_order AND o.company=rt.company
                AND o.clinical_department=rt.department AND o.patient=rt.patient
           WHERE """ + " AND ".join(clauses) + " LIMIT 501", tuple(args),
    )
    if len(rows) > 500:
        frappe.throw("组内待排医嘱超过500张，请缩小机构、科室或患者范围。")
    return {row[0] for row in rows}


def allows_task(doc, user):
    if not _planning.get() or not doc.get("therapy_team"):
        return False
    predicate = condition("task", user).replace("%", "%%")
    return bool(frappe.db.sql(
        "SELECT task.name FROM `tabRehab Treatment Task` task WHERE task.name=%s AND " + predicate,
        (doc.name,),
    ))


def allows_order(doc, user):
    if not _planning.get() or not _visible_link("Patient", doc.patient, user) or not _visible_link("Company", doc.company, user):
        return False
    predicate = condition("rt", user).replace("%", "%%")
    return bool(frappe.db.sql(
        """SELECT rt.name FROM `tabRehab Treatment Task` rt
           WHERE rt.rehab_order=%s AND rt.patient=%s AND rt.company=%s AND rt.department=%s
             AND """ + predicate + " LIMIT 1",
        (doc.name, doc.patient, doc.company, doc.clinical_department),
    ))
