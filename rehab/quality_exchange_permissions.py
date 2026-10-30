"""Copied format and package data never bypass current report permissions."""
import frappe
from rehab.assessment_api import _query_for,_visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.quality_exchange_rules import PROFILE,EVENT,PACKAGE
from rehab.quality_permissions import reader

REPORT='Rehab Quality Report'
REPORT_FIELDS={'company','period_start','period_end','catalog_version','catalog','source_dataset','operand_mapping','content_json','content_digest','definition_json','definition_digest','result_json','status','reviewed_by','reviewed_at'}

def sources_readable(user):return fields_allowed(REPORT,REPORT_FIELDS,user)

def query(user=None):
    user=user or frappe.session.user
    if not reader(user) or not sources_readable(user):return '1=0'
    try:
        t=f'`tab{PROFILE}`'
        return f'{t}.company in ({_query_for("Company",user)}) and {t}.reference_report in ({_query_for(REPORT,user)})'
    except frappe.PermissionError:return '1=0'

def package_query(user=None):
    user=user or frappe.session.user
    if not reader(user) or not sources_readable(user):return '1=0'
    try:
        t=f'`tab{PACKAGE}`'
        return f'{t}.company in ({_query_for("Company",user)}) and {t}.format in ({_query_for(PROFILE,user)}) and {t}.report in ({_query_for(REPORT,user)})'
    except frappe.PermissionError:return '1=0'

def event_query(user=None):
    user=user or frappe.session.user
    if not reader(user) or not sources_readable(user):return '1=0'
    try:
        t=f'`tab{EVENT}`'
        return f'{t}.format in ({_query_for(PROFILE,user)}) and (coalesce({t}.package,\'\')=\'\' or {t}.package in ({_query_for(PACKAGE,user)}))'
    except frappe.PermissionError:return '1=0'

def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not reader(user) or not sources_readable(user):return False
    if doc.doctype==PROFILE:return bool(_visible_link('Company',doc.company,user) and _visible_link(REPORT,doc.reference_report,user))
    if doc.doctype==PACKAGE:return bool(_visible_link('Company',doc.company,user) and _visible_link(PROFILE,doc.format,user) and _visible_link(REPORT,doc.report,user))
    return bool(doc.doctype==EVENT and _visible_link(PROFILE,doc.format,user) and (not doc.get('package') or _visible_link(PACKAGE,doc.package,user)))
