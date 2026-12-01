"""Native episode/field scope remains mandatory even on copied follow-up facts."""
from rehab.function_access import business_functions
import frappe
from rehab.assessment_api import _query_for, _visible_link
from rehab.permissions import ROLES, is_manager

PLAN = 'Rehab Followup Plan'
TASK = 'Rehab Followup Task'
TEMPLATE = 'Rehab Followup Template'
NATIVE_FIELDS = {'patient', 'patient_name', 'company', 'medical_department', 'admitted_datetime', 'discharge_datetime', 'status'}


def source_fields_allowed(user=None):
    user = user or frappe.session.user
    if user == 'Guest' or not (user == 'Administrator' or ROLES.intersection(business_functions(user))):
        return False
    if not frappe.has_permission('Inpatient Record', 'read', user=user):
        return False
    if user == 'Administrator':
        return True
    from frappe.model import get_permitted_fields
    return NATIVE_FIELDS.issubset(set(get_permitted_fields('Inpatient Record', user=user, permission_type='read')))


def broad(user):
    return is_manager(user) or 'Rehab Auditor' in business_functions(user)


def _source(doctype, user):
    if not source_fields_allowed(user):
        return '1=0'
    t = f'`tab{doctype}`'
    try:
        patients = _query_for('Patient', user)
        companies = _query_for('Company', user)
        admissions = _query_for('Inpatient Record', user)
        departments = _query_for('Medical Department', user)
        return ' and '.join((
            f'{t}.patient in ({patients})', f'{t}.company in ({companies})',
            f'{t}.inpatient_record in ({admissions})',
            f"(coalesce({t}.department,'')='' or {t}.department in ({departments}))",
            f"exists (select 1 from `tabInpatient Record` current_ip where current_ip.name={t}.inpatient_record "
            f"and current_ip.patient in ({patients}) and current_ip.company in ({companies}) "
            f"and (coalesce(current_ip.medical_department,'')='' or current_ip.medical_department in ({departments})))"))
    except frappe.PermissionError:
        return '1=0'


def plan_query(user=None):
    user = user or frappe.session.user
    scope = _source(PLAN, user)
    if not broad(user):
        actor = frappe.db.escape(user)
        scope += f" and (`tab{PLAN}`.created_by={actor} or exists (select 1 from `tab{TASK}` ft where ft.followup_plan=`tab{PLAN}`.name and ft.assigned_to={actor}))"
    return scope


def task_query(user=None):
    user = user or frappe.session.user
    try:
        scope = f'`tab{TASK}`.followup_plan in ({_query_for(PLAN, user)})'
    except frappe.PermissionError:
        return '1=0'
    if not broad(user):
        actor = frappe.db.escape(user)
        scope += f' and (`tab{TASK}`.assigned_to={actor} or exists (select 1 from `tab{PLAN}` fp where fp.name=`tab{TASK}`.followup_plan and fp.created_by={actor}))'
    return scope


def template_query(user=None):
    user = user or frappe.session.user
    if user == 'Guest' or not (is_manager(user) or ROLES.intersection(business_functions(user))):
        return '1=0'
    try:
        clause = f'`tab{TEMPLATE}`.company in ({_query_for("Company", user)})'
    except frappe.PermissionError:
        return '1=0'
    if not is_manager(user) and 'Rehab Clinical Reviewer' not in business_functions(user) and 'Rehab Auditor' not in business_functions(user):
        clause += f" and (`tab{TEMPLATE}`.status!='Draft' or `tab{TEMPLATE}`.created_by={frappe.db.escape(user)})"
    from rehab.followup_bank_permissions import template_sources_query
    clause += ' and '+template_sources_query(user)
    return clause


def _child_query(doctype, user=None, task=False):
    user = user or frappe.session.user
    try:
        clause = f'`tab{doctype}`.followup_plan in ({_query_for(PLAN, user)})'
        if task:
            clause += f' and (`tab{doctype}`.followup_task is null or `tab{doctype}`.followup_task="" or `tab{doctype}`.followup_task in ({_query_for(TASK, user)}))'
        return clause
    except frappe.PermissionError:
        return '1=0'


def revision_query(user=None):
    return _child_query('Rehab Followup Revision', user)


def record_query(user=None):
    return _child_query('Rehab Followup Record', user, task=True)


def event_query(user=None):
    return _child_query('Rehab Followup Event', user, task=True)


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if (ptype or permission_type or 'read') not in ('read', 'select', 'report', 'print') or user == 'Guest':
        return False
    if doc.doctype == TEMPLATE:
        from rehab.followup_bank_permissions import template_sources_visible
        return bool((is_manager(user) or ROLES.intersection(business_functions(user))) and _visible_link('Company', doc.company, user) and
                    (doc.status != 'Draft' or broad(user) or 'Rehab Clinical Reviewer' in business_functions(user) or doc.created_by == user) and template_sources_visible(doc,user))
    if doc.doctype == PLAN:
        if not source_fields_allowed(user) or not all(_visible_link(dt, doc.get(key), user) for dt, key in
                                                     (('Patient', 'patient'), ('Company', 'company'), ('Inpatient Record', 'inpatient_record'))):
            return False
        if doc.get('department') and not _visible_link('Medical Department', doc.department, user):
            return False
        current = frappe.db.get_value('Inpatient Record', doc.inpatient_record,
                                      ['patient', 'company', 'medical_department'], as_dict=True)
        if not current or not all(_visible_link(dt, current.get(field), user) for dt, field in
                                  (('Patient', 'patient'), ('Company', 'company'))):
            return False
        if current.medical_department and not _visible_link('Medical Department', current.medical_department, user):
            return False
        return bool(broad(user) or doc.created_by == user or frappe.db.exists(TASK, {'followup_plan': doc.name, 'assigned_to': user}))
    if not _visible_link(PLAN, doc.get('followup_plan'), user):
        return False
    if doc.doctype == TASK:
        return bool(broad(user) or doc.assigned_to == user or frappe.db.get_value(PLAN, doc.followup_plan, 'created_by') == user)
    if doc.doctype in ('Rehab Followup Record', 'Rehab Followup Event') and doc.get('followup_task'):
        return _visible_link(TASK, doc.followup_task, user)
    return doc.doctype in ('Rehab Followup Revision', 'Rehab Followup Event')
