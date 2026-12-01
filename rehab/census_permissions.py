"""Set-based current scope of every copied patient and vital reference."""
from rehab.function_access import business_functions
import json
import frappe
from rehab.assessment_api import _query_for
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.protocol_permissions import fields_allowed
from rehab.screening_sources import allowed,admission_scope
from rehab.screening_rules import RULE
from rehab.census_rules import RUN


def query(user=None):
    user=user or frappe.session.user;t=f'`tab{RUN}`'
    if not staff(user) or not allowed(dict(age_min=None,age_max=None,vitals=[]),user):return '1=0'
    try:
        clauses=[f'{t}.company in ({_query_for("Company",user)})']
        if not (is_manager(user) or 'Rehab Auditor' in business_functions(user)):clauses.append(f'{t}.actor={frappe.db.escape(user)}')
        definitions=[]
        if fields_allowed(RULE,{'title','content_json','content_digest'},user):
            for row in frappe.get_all(RULE,fields=['name','content_json'],limit_page_length=10001):
                if allowed(json.loads(row.content_json),user):definitions.append(row.name)
        if len(definitions)>10000:return '1=0'
        permitted=','.join(frappe.db.escape(n) for n in definitions) or "''"
        clauses.append(f"JSON_LENGTH({t}.refs_json,'$.rules')=(select count(*) from JSON_TABLE({t}.refs_json,'$.rules[*]' COLUMNS (n varchar(140) PATH '$.name',d varchar(64) PATH '$.digest')) cr inner join `tab{RULE}` rd on rd.name=cr.n collate utf8mb4_unicode_ci and rd.content_digest=cr.d collate utf8mb4_unicode_ci where rd.name in ({permitted}) and rd.name in ({_query_for(RULE,user)}))")
        scope=admission_scope(dict(age_min=None,age_max=None,vitals=[]),user)
        clauses.append(f"JSON_LENGTH({t}.refs_json,'$.admissions')=(select count(*) from JSON_TABLE({t}.refs_json,'$.admissions[*]' COLUMNS (n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company')) ci inner join `tabInpatient Record` ip on ip.name=ci.n collate utf8mb4_unicode_ci and ip.patient=ci.p collate utf8mb4_unicode_ci and ip.company=ci.c collate utf8mb4_unicode_ci where ip.name in ({scope}))")
        from rehab.screening_outpatient_sources import encounter_scope
        escope=encounter_scope(dict(age_min=None,age_max=None,vitals=[]),user)
        clauses.append(f"COALESCE(JSON_LENGTH({t}.refs_json,'$.encounters'),0)=(select count(*) from JSON_TABLE({t}.refs_json,'$.encounters[*]' COLUMNS (n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company')) ce inner join `tabPatient Encounter` pe on pe.name=ce.n collate utf8mb4_unicode_ci and pe.patient=ce.p collate utf8mb4_unicode_ci and pe.company=ce.c collate utf8mb4_unicode_ci where pe.name in ({escope}))")
        try:vscope=_query_for('Vital Signs',user)
        except frappe.PermissionError:vscope="select name from `tabVital Signs` where 1=0"
        clauses.append(f"JSON_LENGTH({t}.refs_json,'$.vitals')=(select count(*) from JSON_TABLE({t}.refs_json,'$.vitals[*]' COLUMNS (n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',i varchar(140) PATH '$.inpatient_record')) cv inner join `tabVital Signs` vs on vs.name=cv.n collate utf8mb4_unicode_ci and vs.patient=cv.p collate utf8mb4_unicode_ci and vs.company=cv.c collate utf8mb4_unicode_ci and vs.inpatient_record=cv.i collate utf8mb4_unicode_ci where vs.name in ({vscope}))")
        clauses.append(f"COALESCE(JSON_LENGTH({t}.refs_json,'$.outpatient_vitals'),0)=(select count(*) from JSON_TABLE({t}.refs_json,'$.outpatient_vitals[*]' COLUMNS (n varchar(140) PATH '$.name',p varchar(140) PATH '$.patient',c varchar(140) PATH '$.company',e varchar(140) PATH '$.encounter')) cv inner join `tabVital Signs` vs on vs.name=cv.n collate utf8mb4_unicode_ci and vs.patient=cv.p collate utf8mb4_unicode_ci and vs.company=cv.c collate utf8mb4_unicode_ci and vs.encounter=cv.e collate utf8mb4_unicode_ci where vs.name in ({vscope}))")
        return ' and '.join(clauses)
    except frappe.PermissionError:return '1=0'


def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if (permission_type or ptype or 'read') not in ('read','select'):return False
    return bool(doc.name and frappe.db.sql(f'select name from `tab{RUN}` where name=%s and ({query(user)})',(doc.name,)))
