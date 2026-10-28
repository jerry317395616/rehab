import frappe
from rehab.assessment_api import _query_for
from rehab.quality_permissions import reader
from rehab.quality_case_rules import CASE,EVENT
from rehab.quality_case_sources import allowed,assessment_allowed

def query(user=None):
    user=user or frappe.session.user;t=f'`tab{CASE}`'
    if not reader(user) or not allowed(user):return '1=0'
    try:
        q=[f'{t}.company in ({_query_for("Company",user)})',f'{t}.patient in ({_query_for("Patient",user)})',f'{t}.department in ({_query_for("Medical Department",user)})',
           f"{t}.inpatient_record in (select ip.name from `tabInpatient Record` ip where ip.patient={t}.patient and ip.company={t}.company and ip.name in ({_query_for('Inpatient Record',user)}) and (coalesce(ip.medical_department,'')='' or ip.medical_department in ({_query_for('Medical Department',user)})))"]
        if assessment_allowed(user):
            q.append(f"JSON_LENGTH({t}.refs_json,'$.assessments')=(select count(*) from JSON_TABLE({t}.refs_json,'$.assessments[*]' COLUMNS (n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',d varchar(140) PATH '$.department')) refs inner join `tabRehab Assessment Task` a on a.name=refs.n collate utf8mb4_unicode_ci and a.patient=refs.p collate utf8mb4_unicode_ci and a.company=refs.c collate utf8mb4_unicode_ci and coalesce(a.department,'')=coalesce(refs.d,'') collate utf8mb4_unicode_ci where a.name in ({_query_for('Rehab Assessment Task',user)}) and (coalesce(a.department,'')='' or a.department in ({_query_for('Medical Department',user)})))")
        else:q.append(f"JSON_LENGTH({t}.refs_json,'$.assessments')=0")
        from rehab.quality_event_sources import permitted,SESSION_FIELDS,ORDER_FIELDS,ASSESSMENT_FIELDS
        if assessment_allowed(user) and permitted('Rehab Assessment Task',ASSESSMENT_FIELDS,user):
            q.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.intervention_assessments'),0)=(select count(*) from JSON_TABLE({t}.refs_json,'$.intervention_assessments[*]' COLUMNS (n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',d varchar(140) PATH '$.department')) r inner join `tabRehab Assessment Task` a on a.name=r.n collate utf8mb4_unicode_ci and a.patient=r.p collate utf8mb4_unicode_ci and a.company=r.c collate utf8mb4_unicode_ci and coalesce(a.department,'')=coalesce(r.d,'') collate utf8mb4_unicode_ci where a.name in ({_query_for('Rehab Assessment Task',user)}) and (coalesce(r.d,'')='' or r.d collate utf8mb4_unicode_ci in ({_query_for('Medical Department',user)})))")
        else:q.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.intervention_assessments'),0)=0")
        if permitted('Therapy Session',SESSION_FIELDS,user) and permitted('Rehab Order',ORDER_FIELDS,user):
            q.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.interventions'),0)=(select count(*) from JSON_TABLE({t}.refs_json,'$.interventions[*]' COLUMNS (s varchar(140) PATH '$.session',o varchar(140) PATH '$.order',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',d varchar(140) PATH '$.department')) r inner join `tabTherapy Session` se on se.name=r.s collate utf8mb4_unicode_ci and se.patient=r.p collate utf8mb4_unicode_ci and se.company=r.c collate utf8mb4_unicode_ci inner join `tabRehab Order` ord on ord.name=r.o collate utf8mb4_unicode_ci and ord.name=se.rehab_order and ord.patient=r.p collate utf8mb4_unicode_ci and ord.company=r.c collate utf8mb4_unicode_ci and coalesce(ord.clinical_department,'')=coalesce(r.d,'') collate utf8mb4_unicode_ci where se.name in ({_query_for('Therapy Session',user)}) and ord.name in ({_query_for('Rehab Order',user)}) and (coalesce(r.d,'')='' or r.d collate utf8mb4_unicode_ci in ({_query_for('Medical Department',user)})))")
        else:q.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.interventions'),0)=0")
        q.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.diagnosis_maps'),0)=(select count(*) from JSON_TABLE({t}.refs_json,'$.diagnosis_maps[*]' COLUMNS (n varchar(140) PATH '$.name',c varchar(140) PATH '$.company')) r inner join `tabRehab Quality Diagnosis Map` dm on dm.name=r.n collate utf8mb4_unicode_ci and dm.company=r.c collate utf8mb4_unicode_ci where dm.name in ({_query_for('Rehab Quality Diagnosis Map',user)}))")
        q.append(f"coalesce(JSON_LENGTH({t}.refs_json,'$.scale_maps'),0)=(select count(*) from JSON_TABLE({t}.refs_json,'$.scale_maps[*]' COLUMNS (n varchar(140) PATH '$.name',c varchar(140) PATH '$.company',tm varchar(140) PATH '$.template')) r inner join `tabRehab Quality Scale Map` sm on sm.name=r.n collate utf8mb4_unicode_ci and sm.company=r.c collate utf8mb4_unicode_ci and sm.template=r.tm collate utf8mb4_unicode_ci where sm.name in ({_query_for('Rehab Quality Scale Map',user)}))")
        return ' and '.join(q)
    except frappe.PermissionError:return '1=0'

def event_query(user=None):
    try:return f'`tab{EVENT}`.quality_case in ({_query_for(CASE,user or frappe.session.user)})'
    except frappe.PermissionError:return '1=0'

def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select') or not reader(user):return False
    if doc.doctype==EVENT:
        from rehab.assessment_api import _visible_link
        return _visible_link(CASE,doc.quality_case,user)
    return bool(frappe.db.sql(f'select name from `tab{CASE}` where name=%s and ({query(user)})',(doc.name,)))
