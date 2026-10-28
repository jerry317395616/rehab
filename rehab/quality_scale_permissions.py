import frappe
from rehab.assessment_api import _query_for
from rehab.protocol_permissions import fields_allowed
from rehab.quality_permissions import reader
from rehab.quality_scale_rules import MAP,EVENT,TEMPLATE,TEMPLATE_FIELDS

FIELDS={'company','template','version','valid_from','valid_to','status','definition_json','definition_digest','created_by','reviewed_by','reviewed_at','review_note'}
EVENT_FIELDS={'mapping','actor','event_time','action','reason','definition_digest'}


def template_allowed(user=None):
    user=user or frappe.session.user
    if not fields_allowed(TEMPLATE,TEMPLATE_FIELDS,user):return False
    if user=='Administrator':return True
    parent=frappe.get_meta(TEMPLATE);child=frappe.get_meta(parent.get_field('parameters').options)
    levels=set(parent.get_permlevel_access(permission_type='read',user=user))
    return child.get_field('assessment_parameter').permlevel in levels


def query(user=None):
    user=user or frappe.session.user;t=f'`tab{MAP}`'
    if not reader(user) or not fields_allowed(MAP,FIELDS,user) or not template_allowed(user):return '1=0'
    try:return f"{t}.company in ({_query_for('Company',user)}) and {t}.template in ({_query_for(TEMPLATE,user)})"
    except frappe.PermissionError:return '1=0'


def event_query(user=None):
    user=user or frappe.session.user
    if not fields_allowed(EVENT,EVENT_FIELDS,user):return '1=0'
    try:return f'`tab{EVENT}`.mapping in ({_query_for(MAP,user)})'
    except frappe.PermissionError:return '1=0'


def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not reader(user):return False
    if doc.doctype==EVENT:
        from rehab.assessment_api import _visible_link
        return _visible_link(MAP,doc.mapping,user)
    return bool(frappe.db.sql(f'select name from `tab{MAP}` where name=%s and ({query(user)})',(doc.name,)))
