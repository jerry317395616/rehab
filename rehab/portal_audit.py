"""Fixed read-only projections for individually authorized hospital portal auditors."""
import frappe
from frappe.permissions import has_user_permission

from rehab.function_access import individual_functions
from rehab.patient_portal_permissions import base_query, native_scope
from rehab.patient_portal_rules import ACCESS, EVENT


def require_auditor():
    if "Rehab Auditor" not in individual_functions(frappe.session.user):
        frappe.throw("需要康复审计专项授权。", frappe.PermissionError)


def project(doc, fields):
    # An individual grant only opens the original level-zero audit projection.
    # Field customization, masking and user restrictions continue to narrow it.
    levels = set(doc.meta.get_permlevel_access(permission_type="read", user=frappe.session.user))
    result = {}
    for key in fields:
        field = doc.meta.get_field(key)
        if key in ("name", "modified"):
            result[key] = doc.get(key)
        elif field and (not field.permlevel or field.permlevel in levels) and not field.get("mask"):
            result[key] = doc.get(key)
    return result


def readable(doc):
    return has_user_permission(doc, frappe.session.user, ptype="read") and native_scope(doc.patient, doc.company)


def access_list(filters, page, fields):
    require_auditor()
    columns = [key for key in fields if key not in ("consent_json", "identity_reference")]
    conditions = [base_query().replace("%", "%%")]
    args = []
    for field in ("company", "patient"):
        if filters.get(field):
            conditions.append(f"`{field}`=%s")
            args.append(filters[field])
    sql = f"SELECT name FROM `tab{ACCESS}` WHERE " + " AND ".join(conditions) + " ORDER BY creation DESC,name DESC"
    start, offset, visible = (page - 1) * 20, 0, 0
    result = []
    while len(result) < 21:
        names = frappe.db.sql(sql + " LIMIT 100 OFFSET %s", (*args, offset), pluck=True)
        for name in names:
            doc = frappe.get_doc(ACCESS, name)
            if readable(doc):
                if visible >= start:
                    result.append(project(doc, columns))
                visible += 1
            if len(result) == 21:
                break
        if len(names) < 100:
            break
        offset += len(names)
    return dict(accesses=result[:20], page=page, has_more=len(result) > 20)


def access_detail(name, fields):
    require_auditor()
    if not frappe.db.exists(ACCESS, name):
        frappe.throw("没有此患者授权档案的访问权限。", frappe.PermissionError)
    doc = frappe.get_doc(ACCESS, name)
    if not readable(doc):
        frappe.throw("没有此患者授权档案的访问权限。", frappe.PermissionError)
    events = []
    for event_id in frappe.get_all(EVENT, filters={"access":name}, pluck="name", order_by="creation desc", limit_page_length=100):
        event = frappe.get_doc(EVENT, event_id)
        if (event.patient, event.company) == (doc.patient, doc.company) and has_user_permission(event, frappe.session.user, ptype="read"):
            events.append(project(event, ("actor","action","event_time","detail")))
    return dict(access=project(doc, fields), can_revoke=False, events=events)
