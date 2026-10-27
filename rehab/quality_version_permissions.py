import frappe
from rehab.assessment_api import _query_for, _visible_link
from rehab.quality_permissions import reader
from rehab.quality_version_rules import CATALOG, EVENT

def query(user=None):
    user=user or frappe.session.user
    if not reader(user):return '1=0'
    try:return f'`tab{CATALOG}`.company in ({_query_for("Company",user)}) and `tab{CATALOG}`.candidate in ({_query_for("Rehab Quality Candidate",user)})'
    except frappe.PermissionError:return '1=0'

def event_query(user=None):
    user=user or frappe.session.user
    if not reader(user):return '1=0'
    try:return f'`tab{EVENT}`.catalog in ({_query_for(CATALOG,user)})'
    except frappe.PermissionError:return '1=0'

def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not reader(user):return False
    if doc.doctype==CATALOG:return _visible_link('Company',doc.company,user) and _visible_link('Rehab Quality Candidate',doc.candidate,user)
    return doc.doctype==EVENT and _visible_link(CATALOG,doc.catalog,user)
