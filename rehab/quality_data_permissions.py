from rehab.function_access import business_functions
import frappe
from rehab.assessment_api import _query_for,_visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.quality_permissions import reader,scope
from rehab.quality_case_sources import allowed,IP_FIELDS
from rehab.quality_data_rules import LEDGER,DATASET,EVENT
from rehab.quality_case_rules import CASE

def resource_query(user=None):
    user=user or frappe.session.user
    if not reader(user):return '1=0'
    try:return f'`tab{LEDGER}`.company in ({_query_for("Company",user)})'
    except frappe.PermissionError:return '1=0'

def dataset_query(user=None):
    user=user or frappe.session.user;t=f'`tab{DATASET}`'
    if not reader(user) or not allowed(user):return '1=0'
    try:
        from rehab.permissions import is_manager
        institutional='1=1' if is_manager(user) or 'Rehab Auditor' in business_functions(user) else '1=0'
        q=[f'{t}.company in ({_query_for("Company",user)})',f"((coalesce({t}.department,'')='' and {institutional}) or {t}.department in ({_query_for('Medical Department',user)}))",
           f"(coalesce({t}.resource_ledger,'')='' or {t}.resource_ledger in ({_query_for(LEDGER,user)}))"]
        if not fields_allowed(LEDGER,{'content_json','content_digest','period_start','period_end','basis','reviewed_by','reviewed_at'},user):q.append(f"coalesce({t}.resource_ledger,'')=''")
        q.append(f"JSON_LENGTH({t}.refs_json,'$.admissions')=(select count(*) from JSON_TABLE({t}.refs_json,'$.admissions[*]' COLUMNS(n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',d varchar(140) PATH '$.department')) r inner join `tabInpatient Record` ip on ip.name=r.n collate utf8mb4_unicode_ci and ip.patient=r.p collate utf8mb4_unicode_ci and ip.company=r.c collate utf8mb4_unicode_ci where ip.name in ({_query_for('Inpatient Record',user)}) and ip.patient in ({_query_for('Patient',user)}) and (coalesce(ip.medical_department,'')='' or ip.medical_department in ({_query_for('Medical Department',user)})) and (coalesce(r.d,'')='' or r.d collate utf8mb4_unicode_ci in ({_query_for('Medical Department',user)})))")
        case_fields={'content_json','source_json','result_json','content_digest','source_digest'}
        if fields_allowed(CASE,case_fields,user):q.append(f"JSON_LENGTH({t}.refs_json,'$.cases')=(select count(*) from JSON_TABLE({t}.refs_json,'$.cases[*]' COLUMNS(n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company')) r inner join `tab{CASE}` qc on qc.name=r.n collate utf8mb4_unicode_ci and qc.patient=r.p collate utf8mb4_unicode_ci and qc.company=r.c collate utf8mb4_unicode_ci where qc.name in ({_query_for(CASE,user)}))")
        else:q.append(f"JSON_LENGTH({t}.refs_json,'$.cases')=0")
        return ' and '.join(q)
    except frappe.PermissionError:return '1=0'

def event_query(user=None):
    user=user or frappe.session.user
    if not reader(user):return '1=0'
    try:return ' or '.join(f"(`tab{EVENT}`.reference_type={frappe.db.escape(dt)} and `tab{EVENT}`.reference_name in ({_query_for(dt,user)}))" for dt in (LEDGER,DATASET))
    except frappe.PermissionError:return '1=0'

def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not reader(user):return False
    if doc.doctype==LEDGER:return _visible_link('Company',doc.company,user)
    if doc.doctype==EVENT:return doc.reference_type in (LEDGER,DATASET) and _visible_link(doc.reference_type,doc.reference_name,user)
    return bool(frappe.db.sql(f'select name from `tab{DATASET}` where name=%s and ({dataset_query(user)})',(doc.name,)))
