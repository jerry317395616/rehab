"""Use actual current inpatient data without granting native record permissions."""
import frappe
from frappe.utils import get_datetime, now_datetime
from rehab.assessment_api import _visible_link, _query_for
from rehab.protocol_permissions import fields_allowed
from rehab.screening_vital_rules import measurement_time

IP_FIELDS = {'patient', 'company', 'medical_department', 'status', 'admitted_datetime', 'diagnosis'}
VITAL_FIELDS = {'patient', 'company', 'inpatient_record', 'signs_date', 'signs_time'}


def patient_fields(rule):
    return {'patient_name', 'inpatient_record'} | ({'dob'} if rule['age_min'] is not None or rule['age_max'] is not None else set())


def vital_fields(rule):
    return VITAL_FIELDS | {row['field'] for row in rule['vitals']}


def allowed(rule, user=None):
    if rule.get('care_setting','Inpatient')=='Outpatient':
        from rehab.screening_outpatient_sources import allowed as outpatient_allowed
        return outpatient_allowed(rule,user)
    user = user or frappe.session.user
    return (fields_allowed('Inpatient Record', IP_FIELDS, user) and fields_allowed('Patient', patient_fields(rule), user)
            and (user == 'Administrator' or not frappe.get_meta('Patient Encounter Diagnosis').get_field('diagnosis').permlevel)
            and (not rule['vitals'] or fields_allowed('Vital Signs', vital_fields(rule), user)))


def admission_scope(rule, user=None):
    user = user or frappe.session.user
    if not allowed(rule, user):
        return 'select name from `tabInpatient Record` where 1=0'
    try:
        return (f"select si.name from `tabInpatient Record` si where si.name in ({_query_for('Inpatient Record',user)}) "
                f"and si.patient in ({_query_for('Patient',user)}) and si.company in ({_query_for('Company',user)}) "
                f"and (coalesce(si.medical_department,'')='' or si.medical_department in ({_query_for('Medical Department',user)}))")
    except frappe.PermissionError:
        return 'select name from `tabInpatient Record` where 1=0'


def facts(admission, rule):
    """Unknown evidence has no inaccessible identifier or value in the projection."""
    if not allowed(rule) or not _visible_link('Inpatient Record', admission):
        frappe.throw('无权读取本规则需要的住院来源字段。', frappe.PermissionError)
    ip = frappe.get_doc('Inpatient Record', admission); ip.check_permission('read')
    for dt, name in (('Patient', ip.patient), ('Company', ip.company), ('Medical Department', ip.medical_department)):
        if name and not _visible_link(dt, name):
            frappe.throw('无权读取本次住院的患者、机构或科室。', frappe.PermissionError)
    person = frappe.get_doc('Patient', ip.patient)
    diagnoses = sorted({r.diagnosis for r in ip.get('diagnosis', []) if r.diagnosis})
    result = dict(admission=ip.name, patient=ip.patient, patient_name=person.patient_name, company=ip.company,
                  department=ip.medical_department or '', current=person.inpatient_record == ip.name and ip.docstatus != 2 and ip.status in ('Admitted', 'Discharge Scheduled'),
                  admitted_at=str(ip.admitted_datetime or ''), diagnoses=diagnoses, vital=None)
    if 'dob' in patient_fields(rule):
        result['dob'] = str(person.dob or '')
    if rule['vitals']:
        # Selecting an older readable value while a newer hidden result exists would
        # misrepresent the patient. Check the actual latest identity internally first.
        rows = frappe.get_all('Vital Signs', filters={'inpatient_record': ip.name, 'patient': ip.patient, 'company': ip.company, 'docstatus': 1},
                              fields=['name', 'signs_date', 'signs_time'], order_by='signs_date desc,signs_time desc,name desc', limit_page_length=1)
        measured = measurement_time(rows[0].signs_date, rows[0].signs_time) if rows else None
        # An undated record, invalid clock, same-day missing clock, or equal
        # timestamp can make the latest observation unknowable. Check the full
        # episode, including inaccessible records, without exposing their identity.
        ambiguous = measured and frappe.db.sql('''
            select name from `tabVital Signs`
            where inpatient_record=%s and patient=%s and company=%s and docstatus=1
              and (signs_date is null or signs_date='0000-00-00'
                   or signs_time < '00:00:00' or signs_time >= '24:00:00'
                   or (signs_time is null and signs_date >= %s)
                   or (signs_date=%s and signs_time=%s and name!=%s))
            limit 1
        ''', (ip.name, ip.patient, ip.company, measured.date(), measured.date(),
              measured.strftime('%H:%M:%S.%f'), rows[0].name))
        if measured and not ambiguous and _visible_link('Vital Signs', rows[0].name):
            vital = frappe.get_doc('Vital Signs', rows[0].name); vital.check_permission('read')
            try:
                admitted = get_datetime(ip.admitted_datetime) if ip.admitted_datetime else None
            except (ValueError, TypeError):
                admitted = None
            if measured and admitted and admitted <= measured <= now_datetime():
                result['vital'] = dict(name=vital.name, measured_at=str(measured), **{r['field']: vital.get(r['field']) for r in rule['vitals']})
    return result
