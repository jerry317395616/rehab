"""Explicitly linked outpatient encounter facts; never infer a visit from dates."""
import frappe
from frappe.model import get_permitted_fields
from frappe.utils import get_datetime,now_datetime,nowdate
from rehab.assessment_api import _visible_link,_query_for
from rehab.protocol_permissions import fields_allowed
from rehab.screening_vital_rules import measurement_time

ENCOUNTER_FIELDS={'patient','company','medical_department','status','encounter_date','encounter_time','diagnosis'}
VITAL_FIELDS={'patient','company','encounter','signs_date','signs_time'}

def patient_fields(rule):
    return {'patient_name'} | ({'dob'} if rule['age_min'] is not None or rule['age_max'] is not None else set())

def allowed(rule,user=None):
    user=user or frappe.session.user
    child=set(get_permitted_fields('Patient Encounter Diagnosis',parenttype='Patient Encounter',user=user,permission_type='read'))
    return bool(fields_allowed('Patient Encounter',ENCOUNTER_FIELDS,user) and 'diagnosis' in child and
        fields_allowed('Patient',patient_fields(rule),user) and
        (not rule['vitals'] or fields_allowed('Vital Signs',VITAL_FIELDS|{x['field'] for x in rule['vitals']},user)))

def encounter_scope(rule,user=None):
    user=user or frappe.session.user
    if not allowed(rule,user):return 'select name from `tabPatient Encounter` where 1=0'
    try:
        return (f"select e.name from `tabPatient Encounter` e where e.name in ({_query_for('Patient Encounter',user)}) "
                f"and e.patient in ({_query_for('Patient',user)}) and e.company in ({_query_for('Company',user)}) "
                f"and (coalesce(e.medical_department,'')='' or e.medical_department in ({_query_for('Medical Department',user)}))")
    except frappe.PermissionError:return 'select name from `tabPatient Encounter` where 1=0'

def facts(encounter,rule):
    if not allowed(rule) or not _visible_link('Patient Encounter',encounter):
        frappe.throw('无权读取门诊规则需要的接诊来源。',frappe.PermissionError)
    visit=frappe.get_doc('Patient Encounter',encounter);visit.check_permission('read')
    for dt,name in (('Patient',visit.patient),('Company',visit.company),('Medical Department',visit.medical_department)):
        if name and not _visible_link(dt,name):frappe.throw('无权读取本次门诊的患者、机构或科室。',frappe.PermissionError)
    person=frappe.get_doc('Patient',visit.patient)
    diagnoses=sorted({r.diagnosis for r in visit.get('diagnosis',[]) if r.diagnosis})
    at=measurement_time(visit.encounter_date,visit.encounter_time)
    current=bool(str(visit.encounter_date)==str(nowdate()) and visit.docstatus!=2 and visit.status in ('Open','Ordered','Completed'))
    if at and at>now_datetime():current=False
    result=dict(care_setting='Outpatient',encounter=visit.name,patient=visit.patient,patient_name=person.patient_name,company=visit.company,
        department=visit.medical_department or '',current=current,encounter_date=str(visit.encounter_date or ''),encounter_at=str(at or ''),diagnoses=diagnoses,vital=None)
    if 'dob' in patient_fields(rule):result['dob']=str(person.dob or '')
    if rule['vitals']:
        rows=frappe.get_all('Vital Signs',filters={'encounter':visit.name,'patient':visit.patient,'company':visit.company,'docstatus':1},
            fields=['name','signs_date','signs_time'],order_by='signs_date desc,signs_time desc,name desc',limit_page_length=1)
        measured=measurement_time(rows[0].signs_date,rows[0].signs_time) if rows else None
        ambiguous=measured and frappe.db.sql('''select name from `tabVital Signs`
            where encounter=%s and patient=%s and company=%s and docstatus=1
              and (signs_date is null or signs_date='0000-00-00' or signs_time < '00:00:00' or signs_time >= '24:00:00'
                   or (signs_time is null and signs_date >= %s) or (signs_date=%s and signs_time=%s and name!=%s)) limit 1''',
            (visit.name,visit.patient,visit.company,measured.date(),measured.date(),measured.strftime('%H:%M:%S.%f'),rows[0].name))
        if measured and at and not ambiguous and at<=measured<=now_datetime() and _visible_link('Vital Signs',rows[0].name):
            vital=frappe.get_doc('Vital Signs',rows[0].name);vital.check_permission('read')
            result['vital']=dict(name=vital.name,measured_at=str(measured),**{r['field']:vital.get(r['field']) for r in rule['vitals']})
    return result
