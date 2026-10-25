"""Company-scoped libraries; patient application receipts do not grant access."""
import frappe
from rehab.assessment_api import _visible_link, _query_for
from rehab.knowledge_permissions import staff, reviewer
from rehab.permissions import is_manager
from rehab.protocol_rules import PROTOCOL, USE, EVENT


def query(user=None):
    user = user or frappe.session.user
    if not staff(user):
        return '1=0'
    try:
        result = f'`tab{PROTOCOL}`.company in ({_query_for("Company", user)})'
    except frappe.PermissionError:
        return '1=0'
    if not (is_manager(user) or reviewer(user) or 'Rehab Auditor' in frappe.get_roles(user)):
        result += f" and (`tab{PROTOCOL}`.status in ('Published','Superseded','Withdrawn') or `tab{PROTOCOL}`.created_by={frappe.db.escape(user)})"
    return result


def use_query(user=None):
    user = user or frappe.session.user
    if not staff(user):
        return '1=0'
    try:
        result = f'`tab{USE}`.patient in ({_query_for("Patient", user)}) and `tab{USE}`.company in ({_query_for("Company", user)})'
        result += f" and (coalesce(`tab{USE}`.source_assessment,'')='' or `tab{USE}`.source_assessment in ({_query_for('Rehab Assessment Task', user)}))"
    except frappe.PermissionError:
        return '1=0'
    if not (is_manager(user) or 'Rehab Auditor' in frappe.get_roles(user)):
        result += f' and `tab{USE}`.actor={frappe.db.escape(user)}'
    return result


def event_query(user=None):
    try:
        return f'`tab{EVENT}`.protocol in ({_query_for(PROTOCOL, user or frappe.session.user)})'
    except frappe.PermissionError:
        return '1=0'


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if (ptype or permission_type or 'read') not in ('read', 'select') or not staff(user):
        return False
    if doc.doctype == PROTOCOL:
        return bool(_visible_link('Company', doc.company, user) and (is_manager(user) or reviewer(user) or
                    'Rehab Auditor' in frappe.get_roles(user) or doc.created_by == user or
                    doc.status in ('Published', 'Superseded', 'Withdrawn')))
    if doc.doctype == USE:
        return bool(_visible_link('Patient', doc.patient, user) and _visible_link('Company', doc.company, user) and
                    (not doc.source_assessment or _visible_link('Rehab Assessment Task', doc.source_assessment, user)) and
                    (doc.actor == user or is_manager(user) or 'Rehab Auditor' in frappe.get_roles(user)))
    return doc.doctype == EVENT and _visible_link(PROTOCOL, doc.protocol, user)
