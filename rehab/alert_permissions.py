from rehab.function_access import business_functions
import frappe
from rehab.alert_rules import SOURCES
from rehab.alert_sources import eligible, source_query, visible
from rehab.assessment_api import _query_for, _visible_link
from rehab.permissions import is_manager

RULE = 'Rehab Alert Rule'
ALERT = 'Rehab Alert'
EVENT = 'Rehab Alert Event'


def rule_query(user=None):
    user = user or frappe.session.user
    if not eligible(user):
        return '1=0'
    try:
        clause = f'`tab{RULE}`.company in ({_query_for("Company", user)})'
    except frappe.PermissionError:
        return '1=0'
    if not is_manager(user) and 'Rehab Auditor' not in business_functions(user):
        clause += f' and `tab{RULE}`.created_by={frappe.db.escape(user)}'
    return clause


def alert_query(user=None):
    user = user or frappe.session.user
    if not eligible(user):
        return '1=0'
    t = f'`tab{ALERT}`'
    source = ' or '.join(source_query(kind, user, t) for kind in SOURCES)
    owner = '1=1' if is_manager(user) else f'{t}.recipient={frappe.db.escape(user)}'
    return f'({owner}) and ({source})'


def event_query(user=None):
    user = user or frappe.session.user
    try:
        return f'`tab{EVENT}`.alert in ({_query_for(ALERT, user)})'
    except frappe.PermissionError:
        return '1=0'


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if (ptype or permission_type or 'read') not in ('read', 'select') or not eligible(user):
        return False
    if doc.doctype == RULE:
        return bool(_visible_link('Company', doc.company, user) and
                    (is_manager(user) or 'Rehab Auditor' in business_functions(user) or doc.created_by == user))
    if doc.doctype == ALERT:
        return bool((is_manager(user) or doc.recipient == user) and doc.kind in SOURCES and
                    doc.source_doctype == SOURCES[doc.kind][0] and visible(doc.kind, doc.source_name, user, doc))
    return doc.doctype == EVENT and _visible_link(ALERT, doc.alert, user)
