"""Explicit episode links and actual assessment time; historical records stay unbound."""
import frappe
from frappe.utils import get_datetime, getdate, now_datetime

SCHEMA = 'episode-time-v1'
INPATIENT_FIELDS = {'patient', 'company', 'status', 'admitted_datetime', 'discharge_datetime'}
ENCOUNTER_FIELDS = {'patient', 'company', 'encounter_date'}


def episode_access(doc, user=None):
    """Bound tasks never disclose an episode after native access is revoked."""
    from rehab.assessment_api import _visible_link
    from rehab.protocol_permissions import fields_allowed
    user = user or frappe.session.user
    inpatient, encounter = doc.get('inpatient_record'), doc.get('patient_encounter')
    if inpatient and encounter:
        return False
    if not inpatient and not encounter:
        return True
    if not fields_allowed('Rehab Assessment Task', {'inpatient_record','patient_encounter','care_setting'}, user):
        return False
    dt, name, required, allowed_care = (('Inpatient Record', inpatient, INPATIENT_FIELDS, ('Inpatient','Bedside'))
        if inpatient else ('Patient Encounter', encounter, ENCOUNTER_FIELDS, ('Outpatient',)))
    if doc.get('care_setting') not in allowed_care or not fields_allowed(dt, required, user) or not _visible_link(dt, name, user):
        return False
    try:
        record = frappe.get_doc(dt, name)
        return record.patient == doc.get('patient') and record.company == doc.get('company') and record.docstatus != 2
    except frappe.DoesNotExistError:
        return False


def episode_query(user):
    """SQL list scope corresponding to episode_access; unbound history remains visible."""
    from rehab.assessment_api import _query_for
    from rehab.protocol_permissions import fields_allowed
    task = '`tabRehab Assessment Task`'
    ip, pe = f"coalesce({task}.inpatient_record,'')", f"coalesce({task}.patient_encounter,'')"
    if not fields_allowed('Rehab Assessment Task', {'inpatient_record','patient_encounter','care_setting'}, user):
        return f"({ip}='' and {pe}='')"
    parts=[]
    for field,dt,required,care,alias in ((ip,'Inpatient Record',INPATIENT_FIELDS,"('Inpatient','Bedside')",'episode_ip'),
                                         (pe,'Patient Encounter',ENCOUNTER_FIELDS,"('Outpatient')",'episode_pe')):
        try:
            scope = _query_for(dt,user) if fields_allowed(dt,required,user) else None
        except frappe.PermissionError:
            scope = None
        if scope:
            parts.append(f"({field}='' or ({task}.care_setting in {care} and exists (select 1 from `tab{dt}` {alias} "
                         f"where {alias}.name={field} and {alias}.name in ({scope}) and {alias}.patient={task}.patient "
                         f"and {alias}.company={task}.company and {alias}.docstatus!=2)))")
        else:
            parts.append(f"{field}=''")
    return '('+' and '.join(parts)+f" and ({ip}='' or {pe}=''))"


def validate_binding(patient, company, care_setting, inpatient_record=None, patient_encounter=None,
                     user=None, assigning=False):
    from rehab.assessment_api import _visible_link
    from rehab.protocol_permissions import fields_allowed

    if inpatient_record and patient_encounter:
        frappe.throw('一次评估只能关联一次住院或一次门诊接诊。')
    for dt, value in (('Inpatient Record', inpatient_record), ('Patient Encounter', patient_encounter)):
        if not value:
            continue
        required = INPATIENT_FIELDS if dt == 'Inpatient Record' else ENCOUNTER_FIELDS
        if not _visible_link(dt, value, user) or not fields_allowed(dt, required, user):
            frappe.throw('您或指定执行人没有关联就诊的读取权限。', frappe.PermissionError)
        record = frappe.get_doc(dt, value)
        if record.patient != patient or record.company != company or record.docstatus == 2:
            frappe.throw('评估就诊关联须与患者及机构一致，且未作废。')
        if dt == 'Inpatient Record':
            if care_setting not in ('Inpatient', 'Bedside'):
                frappe.throw('门诊评估不能关联住院记录。')
            if assigning and (record.status not in ('Admitted', 'Discharge Scheduled') or
                    frappe.db.get_value('Patient', patient, 'inpatient_record') != record.name):
                frappe.throw('新住院评估须关联该患者当前在院记录。')
        elif care_setting != 'Outpatient':
            frappe.throw('住院或床旁评估不能关联门诊接诊。')


def validate_time(doc, require=False):
    value = doc.get('assessed_at')
    if not value:
        if require:
            frappe.throw('提交前请填写实际评估时间（医院时间）。')
        return
    try:
        actual = get_datetime(value)
        if actual.tzinfo is not None:
            raise ValueError()
    except (ValueError, TypeError, OverflowError):
        frappe.throw('实际评估时间无效，请按医院时区填写。')
    if actual > now_datetime():
        frappe.throw('实际评估时间不能晚于当前医院时间。')
    if doc.get('inpatient_record'):
        ip = frappe.get_doc('Inpatient Record', doc.inpatient_record)
        if not ip.admitted_datetime or actual < get_datetime(ip.admitted_datetime):
            frappe.throw('实际评估时间不能早于本次入院时间。')
        if ip.discharge_datetime and actual > get_datetime(ip.discharge_datetime):
            frappe.throw('实际评估时间不能晚于本次出院时间。')
        if ip.status == 'Discharged' and not ip.discharge_datetime:
            frappe.throw('本次住院缺少实际出院时间，请先核对原生住院记录。')
    if doc.get('patient_encounter'):
        pe = frappe.get_doc('Patient Encounter', doc.patient_encounter)
        if not pe.encounter_date or getdate(actual) != getdate(pe.encounter_date):
            frappe.throw('实际评估日期须与关联门诊接诊日期一致。')


def validate_document(doc, operation):
    if doc.get('context_schema') not in (None, '', SCHEMA):
        frappe.throw('评估就诊信息版本无效。')
    if operation in ('assign', 'save', 'submit'):
        validate_binding(doc.patient, doc.company, doc.care_setting, doc.get('inpatient_record'),
                         doc.get('patient_encounter'), assigning=operation == 'assign')
        validate_time(doc, require=operation == 'submit' and doc.get('context_schema') == SCHEMA)
