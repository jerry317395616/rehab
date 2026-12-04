"""Keep JSON-backed roster references inside native source-record permissions too."""
import json
from contextvars import ContextVar
from functools import wraps

import frappe
from rehab.assessment_api import _query_for

PLAN = "Rehab Staff Roster Plan"
SLOT = "Rehab Staff Roster Slot"
_roster_scope = ContextVar("rehab_roster_department_scope", default=None)


def _lead_scope(user):
    from rehab import medical_staff as M
    from rehab.assessment_api import _visible_link

    if not M.ready() or not M._identity_account(user):
        return ()
    profiles = frappe.get_all(
        M.TYPE, filters={"user_id": user, "status": "Active"},
        fields=["department", "employee", M.COMPANY], limit=2,
    )
    if len(profiles) != 1 or not M._employee_active(profiles[0]):
        return ()
    profile = profiles[0]
    company, department = M._owned_company(profile), profile.department
    if not _visible_link("Company", company, user) or not _visible_link("Medical Department", department, user):
        return ()
    return company, department


def roster_department_scope(fn):
    """Apply the department roster grant only inside explicit roster operations."""
    @wraps(fn)
    def wrapped(*args, **kwargs):
        from rehab import charge_access as A
        from rehab.job_permissions import LEAD

        user = frappe.session.user
        if user in ("Guest", "Administrator") or _roster_scope.get() is not None:
            return fn(*args, **kwargs)
        if LEAD not in A.roles() or A.can("User", "read"):
            return fn(*args, **kwargs)
        token = _roster_scope.set((user, _lead_scope(user)))
        try:
            return fn(*args, **kwargs)
        finally:
            _roster_scope.reset(token)
    return wrapped


def department_scope(user=None):
    scoped = _roster_scope.get()
    if scoped is not None and scoped[0] == (user or frappe.session.user):
        return scoped[1]


def require_department(company, department):
    scope = department_scope()
    if scope is not None and scope != (company, department):
        frappe.throw("仅可办理本人所属机构和医疗科室的排班，请核对启用的医务人员档案。", frappe.PermissionError)


def readers(doctype, user):
    from frappe.permissions import AUTOMATIC_ROLES
    roles = set(frappe.get_roles(user)) - set(AUTOMATIC_ROLES)
    if roles:
        roles -= set(frappe.get_all("Role", filters={"name": ["in", list(roles)], "disabled": 1}, pluck="name"))
    return [r for r in frappe.get_meta(doctype).permissions if r.role in roles and not r.permlevel and r.read]


def source_sql(doctype, user):
    rows = readers(doctype, user)
    if user != "Administrator" and not rows:
        return "select name from `tab" + doctype + "` where 1=0"
    try:
        query = _query_for(doctype, user)
    except frappe.PermissionError:
        return "select name from `tab" + doctype + "` where 1=0"
    if user != "Administrator" and rows and all(r.if_owner for r in rows):
        return "select name from `tab" + doctype + "` where owner=" + frappe.db.escape(user) + " and name in (" + query + ")"
    return query


def base(doctype, user):
    if user == "Guest":
        return "1=0"
    actor = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
    rows = readers(doctype, user)
    if not actor or not actor.enabled or actor.user_type != "System User" or user != "Administrator" and not rows:
        return "1=0"
    table = "`tab" + doctype + "`"
    parts = [table + ".company in (" + source_sql("Company", user) + ")", table + ".department in (" + source_sql("Medical Department", user) + ")"]
    scope = department_scope(user)
    if scope is not None:
        if not scope:
            return "1=0"
        company, department = scope
        parts.extend([table + ".company=" + frappe.db.escape(company),
                      table + ".department=" + frappe.db.escape(department)])
    if user != "Administrator" and rows and all(r.if_owner for r in rows):
        parts.append(table + ".owner=" + frappe.db.escape(user))
    return " and ".join(parts)


def json_scope(table, field, path, reference_path, source, alias, user):
    return "not exists (select 1 from JSON_TABLE(" + table + "." + field + ", '" + path + "' columns (reference_name varchar(140) path '" + reference_path + "')) as " + alias + " where reference_name is null or reference_name collate utf8mb4_unicode_ci not in (" + source_sql(source, user) + "))"


def plan_query(user=None):
    user = user or frappe.session.user
    scope = base(PLAN, user)
    if scope == "1=0":
        return scope
    table = "`tab" + PLAN + "`"
    projects = json_scope(table, "slots_json", "$[*].projects[*]", "$", "Therapy Type", "roster_projects", user)
    if department_scope(user) is not None:
        return scope + " and " + projects
    return scope + " and " + json_scope(table, "people_json", "$[*]", "$.therapist", "User", "roster_people", user) + " and " + projects


def slot_query(user=None):
    user = user or frappe.session.user
    scope = base(SLOT, user)
    if scope == "1=0":
        return scope
    table = "`tab" + SLOT + "`"
    projects = json_scope(table, "projects_json", "$[*]", "$", "Therapy Type", "roster_slot_projects", user)
    if department_scope(user) is not None:
        return scope + " and " + projects
    return scope + " and " + table + ".therapist in (" + source_sql("User", user) + ") and " + projects


def references_visible(doctype, names, user):
    if any(not isinstance(name, str) or not name or len(name) > 140 for name in names):
        return False
    names = set(names)
    if not names:
        return True
    query = "select name from `tab" + doctype + "` where name in (" + ",".join(frappe.db.escape(n) for n in names) + ") and name in (" + source_sql(doctype, user) + ")"
    return set(frappe.db.sql(query, pluck=True)) == names


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if base(doc.doctype, user) == "1=0":
        return False
    from rehab.team_catalog import permission as organization_permission
    if not organization_permission(doc, ptype, user, permission_type):
        return False
    scope = department_scope(user)
    if scope is not None and scope != (doc.company, doc.department):
        return False
    try:
        if doc.doctype == PLAN:
            people = [r["therapist"] for r in json.loads(doc.people_json or "[]")]
            projects = [p for r in json.loads(doc.slots_json or "[]") for p in r["projects"]]
        else:
            people, projects = [doc.therapist], json.loads(doc.projects_json or "[]")
    except (ValueError, TypeError, KeyError):
        return False
    return (scope is not None or references_visible("User", people, user)) and references_visible("Therapy Type", projects, user)
