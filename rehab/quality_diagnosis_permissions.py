import frappe
from rehab.assessment_api import _query_for
from rehab.protocol_permissions import fields_allowed
from rehab.quality_permissions import reader
from rehab.quality_diagnosis_rules import MAP,EVENT

FIELDS={'company','version','valid_from','valid_to','status','definition_json','definition_digest','created_by','reviewed_by','reviewed_at','review_note'}
EVENT_FIELDS={'mapping','actor','event_time','action','reason','definition_digest'}

def query(user=None):
    user=user or frappe.session.user;t=f'`tab{MAP}`'
    if not reader(user) or not fields_allowed(MAP,FIELDS,user) or not fields_allowed('Diagnosis',{'diagnosis'},user):return '1=0'
    try:
        return f"{t}.company in ({_query_for('Company',user)}) and JSON_LENGTH({t}.definition_json,'$.rows')=(select count(*) from JSON_TABLE({t}.definition_json,'$.rows[*]' COLUMNS(n varchar(140) PATH '$.diagnosis')) r inner join tabDiagnosis d on d.name=r.n collate utf8mb4_unicode_ci where d.name in ({_query_for('Diagnosis',user)}))"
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
