import frappe
from rehab.assessment_api import _query_for, _visible_link
from rehab.quality_permissions import reader
from rehab.quality_discovery_rules import CANDIDATE, REVIEW

def candidate_query(user=None):
    user = user or frappe.session.user
    if not reader(user): return '1=0'
    try: return f'`tab{CANDIDATE}`.company in ({_query_for("Company", user)})'
    except frappe.PermissionError: return '1=0'

def review_query(user=None):
    user = user or frappe.session.user
    if not reader(user): return '1=0'
    try: return f'`tab{REVIEW}`.candidate in ({_query_for(CANDIDATE, user)})'
    except frappe.PermissionError: return '1=0'

def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read', 'select') or not reader(user): return False
    if doc.doctype == CANDIDATE: return _visible_link('Company', doc.company, user)
    return doc.doctype == REVIEW and _visible_link(CANDIDATE, doc.candidate, user)
