"""Keep JSON-backed roster references inside native source-record permissions too."""
import json
import frappe
from rehab.assessment_api import _query_for

PLAN = "Rehab Staff Roster Plan"
SLOT = "Rehab Staff Roster Slot"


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
    return scope + " and " + json_scope(table, "people_json", "$[*]", "$.therapist", "User", "roster_people", user) + " and " + json_scope(table, "slots_json", "$[*].projects[*]", "$", "Therapy Type", "roster_projects", user)


def slot_query(user=None):
    user = user or frappe.session.user
    scope = base(SLOT, user)
    if scope == "1=0":
        return scope
    table = "`tab" + SLOT + "`"
    return scope + " and " + table + ".plan in (" + source_sql(PLAN, user) + ") and " + table + ".therapist in (" + source_sql("User", user) + ") and " + json_scope(table, "projects_json", "$[*]", "$", "Therapy Type", "roster_slot_projects", user)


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
    try:
        if doc.doctype == PLAN:
            people = [r["therapist"] for r in json.loads(doc.people_json or "[]")]
            projects = [p for r in json.loads(doc.slots_json or "[]") for p in r["projects"]]
        else:
            if not references_visible(PLAN, [doc.plan], user):
                return False
            people, projects = [doc.therapist], json.loads(doc.projects_json or "[]")
    except (ValueError, TypeError, KeyError):
        return False
    return references_visible("User", people, user) and references_visible("Therapy Type", projects, user)
