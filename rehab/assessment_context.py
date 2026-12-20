"""Explicit episode links and actual assessment time; historical records stay unbound."""
import json
from rehab.function_access import business_functions
from contextvars import ContextVar
import frappe
from frappe.utils import get_datetime, getdate, now_datetime

SCHEMA = 'episode-time-v1'
INPATIENT_FIELDS = {'patient', 'company', 'status', 'admitted_datetime', 'discharge_datetime'}
ENCOUNTER_FIELDS = {'patient', 'company', 'encounter_date'}


def assigned_projection(doc, user):
    """Only the currently assigned therapist or nurse can use task context."""
    role = doc.get('assigned_role')
    return bool(doc.get('assigned_to') == user and role in ('Rehab Therapist', 'Rehab Nurse')
                and role in business_functions(user))


def episode_access(doc, user=None):
    """Verify native access or the assigned worker's minimal task context."""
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
    if doc.get('care_setting') not in allowed_care:
        return False
    native = fields_allowed(dt, required, user) and _visible_link(dt, name, user)
    if not native and not assigned_projection(doc, user):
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
    projected_roles = sorted(set(business_functions(user)).intersection(('Rehab Therapist', 'Rehab Nurse')))
    projection = '1=0'
    if projected_roles:
        roles = ','.join(frappe.db.escape(role) for role in projected_roles)
        projection = f"({task}.assigned_to={frappe.db.escape(user)} and {task}.assigned_role in ({roles}))"
    for field,dt,required,care,alias in ((ip,'Inpatient Record',INPATIENT_FIELDS,"('Inpatient','Bedside')",'episode_ip'),
                                         (pe,'Patient Encounter',ENCOUNTER_FIELDS,"('Outpatient')",'episode_pe')):
        try:
            scope = _query_for(dt,user) if fields_allowed(dt,required,user) else None
        except frappe.PermissionError:
            scope = None
        native = f"{alias}.name in ({scope})" if scope else '1=0'
        parts.append(f"({field}='' or ({task}.care_setting in {care} and exists (select 1 from `tab{dt}` {alias} "
                     f"where {alias}.name={field} and ({native} or {projection}) and {alias}.patient={task}.patient "
                     f"and {alias}.company={task}.company and {alias}.docstatus!=2)))")
    return '('+' and '.join(parts)+f" and ({ip}='' or {pe}=''))"


def validate_binding(patient, company, care_setting, inpatient_record=None, patient_encounter=None,
                     user=None, assigning=False, assigned_role=None):
    from rehab.assessment_api import _visible_link
    from rehab.protocol_permissions import fields_allowed

    if inpatient_record and patient_encounter:
        frappe.throw('一次评估只能关联一次住院或一次门诊接诊。')
    for dt, value in (('Inpatient Record', inpatient_record), ('Patient Encounter', patient_encounter)):
        if not value:
            continue
        required = INPATIENT_FIELDS if dt == 'Inpatient Record' else ENCOUNTER_FIELDS
        native = _visible_link(dt, value, user) and fields_allowed(dt, required, user)
        projected = bool(user and assigned_role in ('Rehab Therapist', 'Rehab Nurse')
                         and assigned_role in business_functions(user)
                         and fields_allowed('Rehab Assessment Task', {'inpatient_record','patient_encounter','care_setting'}, user))
        if not native and not projected:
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


def permits_reassessment(doc, pe, actual, *, writing=False):
    """Check the task's own verified episode. Never infer membership from a date or patient."""
    if (not doc.get('name') or doc.get('stage') not in ('Interim','Final')
            or doc.get('context_schema') != SCHEMA or doc.get('care_setting') != 'Outpatient'
            or doc.get('inpatient_record') or not doc.get('patient_encounter')
            or not pe or not pe.get('encounter_date') or pe.get('docstatus') == 2
            or pe.get('status') == 'Cancelled'
            or (doc.get('patient_encounter'), doc.get('patient'), doc.get('company')) !=
               (pe.get('name'),pe.get('patient'),pe.get('company'))
            or getdate(actual) <= getdate(pe.get('encounter_date'))):
        return False
    from rehab.patient_episode_rules import EPISODE, LINK, active_key, source_digest, source_identity
    identity = source_identity('assessments', doc)
    digest = source_digest(identity)
    # A single active_key represents one document. Only inspect its binding,
    # without exposing the episode or granting the assignee patient-centre access.
    link = frappe.db.get_value(LINK, {'active_key': active_key(identity), 'status':'Active',
        'patient':doc.patient,'company':doc.company,'match_basis':'Matched',
        'section':'assessments','source_name':doc.name,'source_digest':digest},
        ['episode','source_json'],as_dict=True,for_update=writing)
    if not link:
        return False
    try:
        if source_digest(json.loads(link.source_json)) != digest:
            return False
    except (ValueError,TypeError):
        return False
    episode = frappe.db.get_value(EPISODE, {'name':link.episode, 'patient':doc.patient,
        'company':doc.company,'encounter_key':identity['encounter_key']},
        ['status','starts_on','ends_on','closed_at'], as_dict=True,for_update=writing)
    if not episode or not episode.starts_on or not episode.ends_on:
        return False
    if episode.status != 'Active':
        # Already submitted assessments remain readable after normal closure.
        if (writing or episode.status!='Closed' or not episode.closed_at
                or doc.get('status')!='Completed' or doc.get('docstatus')!=1
                or not doc.get('submitted_at') or get_datetime(doc.submitted_at)>get_datetime(episode.closed_at)):
            return False
    return getdate(episode.starts_on) <= getdate(actual) <= getdate(episode.ends_on)


def validate_time(doc, require=False, *, writing=False):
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
            if permits_reassessment(doc, pe, actual, writing=writing):
                return
            if doc.get('stage') in ('Interim','Final'):
                frappe.throw('跨日复评须在原就诊已关联的有效疗程内。请由医师在诊疗概览中核对评估任务的疗程关联和日期。')
            frappe.throw('实际评估日期须与关联门诊接诊日期一致。')


def validate_document(doc, operation):
    if doc.get('context_schema') not in (None, '', SCHEMA):
        frappe.throw('评估就诊信息版本无效。')
    if operation in ('assign', 'save', 'submit'):
        user = assignment_actor(doc) if operation == "assign" else frappe.session.user
        role = doc.get('assigned_role') if doc.get('assigned_to') == user else None
        validate_binding(doc.patient, doc.company, doc.care_setting, doc.get('inpatient_record'),
                         doc.get('patient_encounter'), user=user, assigning=operation == 'assign', assigned_role=role)
        validate_time(doc, writing=True, require=operation == 'submit' and doc.get('context_schema') == SCHEMA)


def require_initial_date(encounter, stage, due_date):
    """A deadline never authorizes a future outpatient initial assessment."""
    if not encounter or stage != "Initial":
        return
    date = frappe.db.get_value("Patient Encounter", encounter, "encounter_date")
    if not date or not due_date or getdate(due_date) != getdate(date):
        frappe.throw("门诊初评要求完成日期须与本次接诊日期一致。")
    if getdate(date) != getdate():
        frappe.throw("门诊初评须在本次接诊当天开立或分派，请核对接诊记录。")


_inserting = ContextVar("assessment_route_insert",default=None)

def assignment_actor(doc):
    """A routed insert checks the exact recipient's visit binding, never grants the lead visit access."""
    expected=_inserting.get()
    if expected is not None and expected==(doc.request_key,doc.patient,doc.assigned_to,doc.assessment_template,doc.department):
        return doc.assigned_to
    return frappe.session.user
