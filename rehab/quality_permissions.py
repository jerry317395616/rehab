from rehab.function_access import business_functions
import frappe
from rehab.assessment_api import _query_for,_visible_link
from rehab.knowledge_permissions import staff,reviewer
from rehab.permissions import is_manager
from rehab.quality_rules import REPORT,EVENT,CHECK


def reader(user=None):
    user=user or frappe.session.user
    return staff(user) and (is_manager(user) or reviewer(user) or 'Rehab Auditor' in business_functions(user))


def writer(user=None):
    return reader(user) and (is_manager(user) or reviewer(user))


def scope(company,department,user=None):
    user=user or frappe.session.user
    return reader(user) and _visible_link('Company',company,user) and (_visible_link('Medical Department',department,user) if department else is_manager(user) or 'Rehab Auditor' in business_functions(user))


def query(user=None):
    user=user or frappe.session.user;t=f'`tab{REPORT}`'
    if not reader(user):return '1=0'
    try:mapping_query=_query_for('Rehab Quality Operand Mapping',user)
    except frappe.PermissionError:mapping_query='select name from `tabRehab Quality Operand Mapping` where 1=0'
    try:
        empty="1=1" if is_manager(user) or 'Rehab Auditor' in business_functions(user) else '1=0'
        return f"{t}.company in ({_query_for('Company',user)}) and ((coalesce({t}.department,'')='' and {empty}) or {t}.department in ({_query_for('Medical Department',user)})) and (coalesce({t}.source_dataset,'')='' or {t}.source_dataset in ({_query_for('Rehab Quality Dataset',user)})) and (coalesce({t}.catalog,'')='' or {t}.catalog in ({_query_for('Rehab Quality Catalog Version',user)})) and (coalesce({t}.operand_mapping,'')='' or {t}.operand_mapping in ({mapping_query}))"
    except frappe.PermissionError:return '1=0'


def event_query(user=None):
    user=user or frappe.session.user
    if not reader(user):return '1=0'
    try:return f'`tab{EVENT}`.report in ({_query_for(REPORT,user)})'
    except frappe.PermissionError:return '1=0'


def check_query(user=None):
    user=user or frappe.session.user
    if not reader(user):return '1=0'
    try:return f'`tab{CHECK}`.company in ({_query_for("Company",user)})'
    except frappe.PermissionError:return '1=0'


def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select'):return False
    if doc.doctype==REPORT:return scope(doc.company,doc.department,user) and (not doc.get('source_dataset') or _visible_link('Rehab Quality Dataset',doc.source_dataset,user)) and (not doc.get('catalog') or _visible_link('Rehab Quality Catalog Version',doc.catalog,user)) and (not doc.get('operand_mapping') or _visible_link('Rehab Quality Operand Mapping',doc.operand_mapping,user))
    if doc.doctype==CHECK:return reader(user) and _visible_link('Company',doc.company,user)
    return doc.doctype==EVENT and reader(user) and _visible_link(REPORT,doc.report,user)
