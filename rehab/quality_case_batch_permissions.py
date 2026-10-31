import frappe
from rehab.assessment_api import _query_for
from rehab.protocol_permissions import fields_allowed
from rehab.quality_permissions import reader
from rehab.quality_case_sources import allowed,assessment_allowed
from rehab.quality_case_batch_rules import BATCH

FIELDS={'company','actor','params_json','results_json','refs_json','data_digest','preview_digest','created_count','skipped_count'}


def query(user=None):
    user=user or frappe.session.user;t=f'`tab{BATCH}`'
    from rehab.quality_case_api import FIELDS as CASE_FIELDS
    if (not reader(user) or not allowed(user) or not fields_allowed(BATCH,FIELDS,user) or
        not fields_allowed('Rehab Quality Case',set(CASE_FIELDS)|{'content_json','source_json','result_json'},user)):return '1=0'
    try:
        clauses=[
          '1=1' if assessment_allowed(user) else f"JSON_LENGTH({t}.params_json,'$.scale_maps')=0",
          f"{t}.company in ({_query_for('Company',user)})",
          f"(coalesce(JSON_UNQUOTE(JSON_EXTRACT({t}.params_json,'$.diagnosis_map')),'')='' or JSON_UNQUOTE(JSON_EXTRACT({t}.params_json,'$.diagnosis_map')) in ({_query_for('Rehab Quality Diagnosis Map',user)}))",
          f"JSON_LENGTH({t}.params_json,'$.scale_maps')=(select count(*) from JSON_TABLE({t}.params_json,'$.scale_maps[*]' COLUMNS(n varchar(140) PATH '$')) r inner join `tabRehab Quality Scale Map` sm on sm.name=r.n collate utf8mb4_unicode_ci where sm.name in ({_query_for('Rehab Quality Scale Map',user)}))",
          f"JSON_LENGTH({t}.refs_json,'$.admissions')=(select count(*) from JSON_TABLE({t}.refs_json,'$.admissions[*]' COLUMNS(n varchar(140) PATH '$.admission',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',d varchar(140) PATH '$.department')) r inner join `tabInpatient Record` ip on ip.name=r.n collate utf8mb4_unicode_ci and ip.patient=r.p collate utf8mb4_unicode_ci and ip.company=r.c collate utf8mb4_unicode_ci where ip.name in ({_query_for('Inpatient Record',user)}) and ip.patient in ({_query_for('Patient',user)}) and r.d collate utf8mb4_unicode_ci in ({_query_for('Medical Department',user)}) and (coalesce(ip.medical_department,'')='' or ip.medical_department in ({_query_for('Medical Department',user)})))",
          f"JSON_LENGTH({t}.refs_json,'$.cases')=(select count(*) from JSON_TABLE({t}.refs_json,'$.cases[*]' COLUMNS(n varchar(140) PATH '$.name',i varchar(140) PATH '$.admission',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company')) r inner join `tabRehab Quality Case` qc on qc.name=r.n collate utf8mb4_unicode_ci and qc.inpatient_record=r.i collate utf8mb4_unicode_ci and qc.patient=r.p collate utf8mb4_unicode_ci and qc.company=r.c collate utf8mb4_unicode_ci where qc.name in ({_query_for('Rehab Quality Case',user)}))"
          ,f"JSON_LENGTH({t}.refs_json,'$.assessments')=(select count(*) from JSON_TABLE({t}.refs_json,'$.assessments[*]' COLUMNS(n varchar(140) PATH '$.name',i varchar(140) PATH '$.admission',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',d varchar(140) PATH '$.department')) r inner join `tabRehab Assessment Task` a on a.name=r.n collate utf8mb4_unicode_ci and a.inpatient_record=r.i collate utf8mb4_unicode_ci and a.patient=r.p collate utf8mb4_unicode_ci and a.company=r.c collate utf8mb4_unicode_ci and coalesce(a.department,'')=r.d collate utf8mb4_unicode_ci where a.name in ({_query_for('Rehab Assessment Task',user)}) and (coalesce(r.d,'')='' or r.d collate utf8mb4_unicode_ci in ({_query_for('Medical Department',user)})))"
        ]
        from rehab.quality_event_sources import permitted,SESSION_FIELDS,ORDER_FIELDS,ASSESSMENT_FIELDS
        if permitted('Therapy Session',SESSION_FIELDS,user) and permitted('Rehab Order',ORDER_FIELDS,user):
            clauses.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.interventions'),0)=(select count(*) from JSON_TABLE({t}.refs_json,'$.interventions[*]' COLUMNS (s varchar(140) PATH '$.session',o varchar(140) PATH '$.order',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',d varchar(140) PATH '$.department')) r inner join `tabTherapy Session` se on se.name=r.s collate utf8mb4_unicode_ci and se.patient=r.p collate utf8mb4_unicode_ci and se.company=r.c collate utf8mb4_unicode_ci inner join `tabRehab Order` ord on ord.name=r.o collate utf8mb4_unicode_ci and ord.name=se.rehab_order and ord.patient=r.p collate utf8mb4_unicode_ci and ord.company=r.c collate utf8mb4_unicode_ci and coalesce(ord.clinical_department,'')=coalesce(r.d,'') collate utf8mb4_unicode_ci where se.name in ({_query_for('Therapy Session',user)}) and ord.name in ({_query_for('Rehab Order',user)}) and (coalesce(r.d,'')='' or r.d collate utf8mb4_unicode_ci in ({_query_for('Medical Department',user)})))")
        else:clauses.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.interventions'),0)=0")
        if assessment_allowed(user) and permitted('Rehab Assessment Task',ASSESSMENT_FIELDS,user):
            clauses.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.intervention_assessments'),0)=(select count(*) from JSON_TABLE({t}.refs_json,'$.intervention_assessments[*]' COLUMNS (n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',d varchar(140) PATH '$.department')) r inner join `tabRehab Assessment Task` a on a.name=r.n collate utf8mb4_unicode_ci and a.patient=r.p collate utf8mb4_unicode_ci and a.company=r.c collate utf8mb4_unicode_ci and coalesce(a.department,'')=coalesce(r.d,'') collate utf8mb4_unicode_ci where a.name in ({_query_for('Rehab Assessment Task',user)}) and (coalesce(r.d,'')='' or r.d collate utf8mb4_unicode_ci in ({_query_for('Medical Department',user)})))")
        else:clauses.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.intervention_assessments'),0)=0")
        return ' and '.join(clauses)
    except frappe.PermissionError:return '1=0'


def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not reader(user):return False
    return bool(frappe.db.sql(f'select name from `tab{BATCH}` where name=%s and ({query(user)})',(doc.name,)))
