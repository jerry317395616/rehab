"""Require current native access to the company, catalog and reference dataset."""
import frappe
from rehab.assessment_api import _query_for,_visible_link
from rehab.quality_permissions import reader
from rehab.quality_mapping_rules import MAPPING,EVENT
from rehab.protocol_permissions import fields_allowed

def sources_readable(user):
    # Raw dataset JSON is deliberately private (permlevel 1). Its patient rows
    # are never exposed here: dataset_query/permission check every underlying
    # patient, admission, assessment, case and ledger field on the user's behalf.
    return fields_allowed('Rehab Quality Catalog Version',{'company','definition_json','definition_digest','status','candidate'},user) and fields_allowed('Rehab Quality Dataset',{'data_digest','company','status','review_status'},user)

def query(user=None):
    user=user or frappe.session.user
    if not reader(user) or not sources_readable(user):return '1=0'
    try:
        table=f'`tab{MAPPING}`'
        return f'{table}.company in ({_query_for("Company",user)}) and {table}.catalog in ({_query_for("Rehab Quality Catalog Version",user)}) and {table}.reference_dataset in ({_query_for("Rehab Quality Dataset",user)})'
    except frappe.PermissionError:return '1=0'

def event_query(user=None):
    user=user or frappe.session.user
    if not reader(user):return '1=0'
    try:return f'`tab{EVENT}`.mapping in ({_query_for(MAPPING,user)})'
    except frappe.PermissionError:return '1=0'

def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not reader(user) or not sources_readable(user):return False
    if doc.doctype==MAPPING:
        return bool(_visible_link('Company',doc.company,user) and _visible_link('Rehab Quality Catalog Version',doc.catalog,user) and _visible_link('Rehab Quality Dataset',doc.reference_dataset,user))
    return doc.doctype==EVENT and _visible_link(MAPPING,doc.mapping,user)
