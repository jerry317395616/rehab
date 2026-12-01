"""Permission projections for each supported source, including native field levels."""
from rehab.function_access import business_functions
import frappe
from frappe.model import get_permitted_fields
from rehab.alert_rules import SOURCES, INSTITUTIONAL_KINDS
from rehab.assessment_api import _query_for, _visible_link
from rehab.permissions import ROLES

EXTRA = {
    'PreDischarge': {'medical_department', 'expected_discharge'},
    'OrderReviewOverdue': {'clinical_department', 'clinical_reviewer', 'submitted_at'},
    'OrderSignatureOverdue': {'clinical_department', 'reviewed_at'},
    'QualityCaseReviewOverdue': {'department', 'inpatient_record', 'reviewer', 'review_cycle'},
    # refs_json is a protected internal permission index; quality-case row
    # permissions consult it without granting users access to the index itself.
    'QualityCaseSourceStale': {'department', 'inpatient_record', 'content_json', 'source_json', 'source_digest', 'result_json'},
    'ScreeningReviewOverdue': {'inpatient_record', 'recipient', 'rule'},
    'QualityReportReviewOverdue': {'department', 'reviewer', 'review_cycle', 'source_dataset', 'catalog', 'operand_mapping'},
    'QualityResourceReviewOverdue': {'period_start', 'period_end', 'basis', 'content_json', 'content_digest', 'created_by', 'last_edited_by', 'reviewer', 'review_cycle'},
    'QualityDatasetReviewOverdue': {'department', 'period_start', 'period_end', 'mode', 'actor', 'review_status', 'reviewer', 'review_cycle', 'resource_ledger', 'coverage_reference', 'requested_at', 'finished_at', 'data_digest', 'error_note', 'reviewed_by', 'reviewed_at', 'review_note', 'modified'},
    'AssessmentOverdue': {'department', 'assigned_to', 'due_date'},
    'TreatmentOverdue': {'department', 'assigned_to', 'ends_at'},
    'NursingOverdue': {'department', 'assigned_to', 'due_at'},
    'FollowupOverdue': {'department', 'assigned_to', 'due_on', 'followup_plan'},
    'ClinicalDraftOverdue': {'department'},
    'ClinicalAdverse': {'department', 'submitted_at', 'adverse_event'},
    'EvaluationAdverse': {'care_course', 'submitted_at', 'adverse_event'},
    'FollowupAction': {'followup_plan', 'submitted_at', 'record_json'},
}


def eligible(user):
    state = frappe.db.get_value('User', user, ['enabled', 'user_type'], as_dict=True)
    return bool(user != 'Guest' and state and state.enabled and state.user_type == 'System User' and
                (user == 'Administrator' or ROLES.intersection(business_functions(user))))


def fields_allowed(kind, user):
    dt = SOURCES[kind][0]
    required={'company', 'status', SOURCES[kind][1]} | EXTRA[kind]
    if kind=='ScreeningReviewOverdue':
        # The review start belongs to an immutable screening event, not a
        # writable or backfilled field on the case.
        required.remove('review_requested_at')
        event_fields={'screening_case','rule','action','event_time','source_vital'}
        if not frappe.has_permission('Rehab Screening Event','read',user=user):return False
        if user!='Administrator' and not event_fields.issubset(set(get_permitted_fields('Rehab Screening Event',user=user,permission_type='read'))):return False
    if kind not in INSTITUTIONAL_KINDS:required.add('patient')
    return bool(eligible(user) and frappe.has_permission(dt, 'read', user=user) and
                (user == 'Administrator' or required.issubset(
                    set(get_permitted_fields(dt, user=user, permission_type='read')))))


def identity(doc):
    department = (frappe.db.get_value('Inpatient Record',doc.inpatient_record,'medical_department') if doc.doctype=='Rehab Screening Case'
                  else doc.get('medical_department') if doc.doctype == 'Inpatient Record' else doc.get('clinical_department') if doc.doctype == 'Rehab Order' else doc.get('department'))
    if doc.doctype in ('Rehab Course Evaluation', 'Rehab Followup Record'):
        dt, field = ('Rehab Care Course', 'care_course') if doc.doctype == 'Rehab Course Evaluation' else ('Rehab Followup Plan', 'followup_plan')
        department = frappe.db.get_value(dt, doc.get(field), 'department')
    return {'patient': doc.get('patient'), 'company': doc.company, 'department': department or None}


def visible(kind, name, user, expected=None):
    if not fields_allowed(kind, user) or not _visible_link(SOURCES[kind][0], name, user):
        return False
    doc = frappe.get_doc(SOURCES[kind][0], name)
    if kind=='ScreeningReviewOverdue':
        event=latest_screening_event(doc.name)
        if not event or event.rule!=doc.rule or not event.event_time or not _visible_link('Rehab Screening Event',event.name,user):return False
    keys = identity(doc)
    if expected and any(str(keys[k] or '') != str(expected.get(k) or '') for k in keys):
        return False
    if kind in INSTITUTIONAL_KINDS:
        return bool(not keys['patient'] and _visible_link('Company',keys['company'],user) and (not keys['department'] or _visible_link('Medical Department',keys['department'],user)))
    return bool(all(_visible_link(dt, keys[key], user) for key, dt in (('patient', 'Patient'), ('company', 'Company'))) and
                (not keys['department'] or _visible_link('Medical Department', keys['department'], user)))


def latest_screening_event(case):
    """Actual match/rematch event; never infer a cycle from modified/creation."""
    rows=frappe.get_all('Rehab Screening Event',filters={'screening_case':case,'action':['in',['Matched','Rematched','FollowupMatched']]},
                        fields=['name','rule','event_time'],order_by='creation desc, name desc',limit_page_length=1)
    return rows[0] if rows else None


def source_query(kind, user, alert_table):
    if not fields_allowed(kind, user):
        return '1=0'
    dt = SOURCES[kind][0]
    if kind in INSTITUTIONAL_KINDS:
        try:
            native=_query_for(dt,user);company=_query_for('Company',user)
            try:dept=f"({alert_table}.department is null or {alert_table}.department='' or {alert_table}.department in ({_query_for('Medical Department',user)}))"
            except frappe.PermissionError:dept=f"({alert_table}.department is null or {alert_table}.department='')"
        except frappe.PermissionError:return '1=0'
        current_department="''" if kind=='QualityResourceReviewOverdue' else "coalesce(als.department,'')"
        return (f"({alert_table}.kind={frappe.db.escape(kind)} and {alert_table}.source_name in ({native}) "
                f"and coalesce({alert_table}.patient,'')='' and {alert_table}.company in ({company}) and {dept} "
                f"and exists (select 1 from `tab{dt}` als where als.name={alert_table}.source_name "
                f"and als.company={alert_table}.company and {current_department}=coalesce({alert_table}.department,'')))")
    try:
        native = _query_for(dt, user)
        patient = _query_for('Patient', user)
        company = _query_for('Company', user)
        try:
            dept = f"({alert_table}.department is null or {alert_table}.department='' or {alert_table}.department in ({_query_for('Medical Department', user)}))"
        except frappe.PermissionError:
            dept = f"({alert_table}.department is null or {alert_table}.department='')"
    except frappe.PermissionError:
        return '1=0'
    # Match current native identity, not only the identity copied when an alert was created.
    if dt in ('Rehab Course Evaluation', 'Rehab Followup Record'):
        parent, link = ('Rehab Care Course', 'care_course') if dt == 'Rehab Course Evaluation' else ('Rehab Followup Plan', 'followup_plan')
        current_department = f"(select department from `tab{parent}` ap where ap.name=als.{link})"
    elif dt=='Rehab Screening Case':
        current_department="(select medical_department from `tabInpatient Record` ip where ip.name=als.inpatient_record and ip.patient=als.patient and ip.company=als.company)"
    else:
        current_department = 'als.medical_department' if dt == 'Inpatient Record' else 'als.clinical_department' if dt == 'Rehab Order' else 'als.department'
    event_scope=''
    if kind=='ScreeningReviewOverdue':
        try:events=_query_for('Rehab Screening Event',user)
        except frappe.PermissionError:return '1=0'
        event_scope=(f" and exists (select 1 from `tabRehab Screening Event` current_event where current_event.rule=als.rule "
                     "and current_event.event_time is not null and current_event.name=(select se.name from `tabRehab Screening Event` se "
                     "where se.screening_case=als.name and se.action in ('Matched','Rematched','FollowupMatched') "
                     "order by se.creation desc,se.name desc limit 1) "
                     f"and current_event.name in ({events}))")
    return (f"({alert_table}.kind={frappe.db.escape(kind)} and {alert_table}.source_name in ({native}) "
            f"and {alert_table}.patient in ({patient}) and {alert_table}.company in ({company}) and {dept} "
            f"and exists (select 1 from `tab{dt}` als where als.name={alert_table}.source_name "
            f"and als.patient={alert_table}.patient and als.company={alert_table}.company "
            f"and coalesce({current_department},'')=coalesce({alert_table}.department,''){event_scope}))")
