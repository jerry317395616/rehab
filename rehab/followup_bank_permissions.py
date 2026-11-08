"""Department and native diagnosis scope for the reusable follow-up bank."""
import frappe
import json
from rehab.assessment_api import _query_for, _visible_link
from rehab.permissions import ROLES

QUESTION = 'Rehab Followup Question'
QUESTIONNAIRE = 'Rehab Followup Questionnaire'
EVENT = 'Rehab Followup Bank Event'
DISEASE = 'Rehab Followup Disease'
ITEM = 'Rehab Followup Questionnaire Item'


def roles(user=None):
    from rehab.patient_v7_api import live_roles
    return live_roles(user)


def manager(user=None):
    user=user or frappe.session.user
    return user=='Administrator' or 'Rehab Manager' in roles(user)


def broad(user):return manager(user) or 'Rehab Auditor' in roles(user)


def reader(user=None):
    user = user or frappe.session.user
    if user == 'Guest':return False
    staff = frappe.db.get_value('User', user, ['enabled', 'user_type'], as_dict=True)
    return bool(staff and staff.enabled and staff.user_type == 'System User'
                and (user == 'Administrator' or ROLES.intersection(roles(user))))


def query(doctype, user=None):
    user = user or frappe.session.user
    if not reader(user):return '1=0'
    try:
        companies = _query_for('Company', user)
        departments = _query_for('Medical Department', user)
    except frappe.PermissionError:return '1=0'
    try:diagnoses = _query_for('Diagnosis', user)
    except frappe.PermissionError:diagnoses = 'select name from tabDiagnosis where 1=0'
    table = f'`tab{doctype}`'
    scope = (f'{table}.company in ({companies}) and {table}.department in ({departments}) and not exists '
             f'(select 1 from `tab{DISEASE}` fd where fd.parent={table}.name and '
             f'fd.parenttype={frappe.db.escape(doctype)} and fd.parentfield="diagnoses" '
             f'and fd.diagnosis not in ({diagnoses}))')
    if not broad(user) and 'Rehab Clinical Reviewer' not in roles(user):
        if doctype == EVENT:scope += f' and {table}.created_by={frappe.db.escape(user)}'
        else:scope += f" and ({table}.status!='Draft' or {table}.created_by={frappe.db.escape(user)})"
    return scope


def question_query(user=None):return query(QUESTION, user)
def questionnaire_query(user=None):return query(QUESTIONNAIRE, user)
def event_query(user=None):return query(EVENT, user)


def template_sources_query(user=None):
    user = user or frappe.session.user
    try:
        questions = _query_for(QUESTION,user);forms = _query_for(QUESTIONNAIRE,user)
    except frappe.PermissionError:
        questions = f'select name from `tab{QUESTION}` where 1=0'
        forms = f'select name from `tab{QUESTIONNAIRE}` where 1=0'
    return ("not exists (select 1 from JSON_TABLE(`tabRehab Followup Template`.rules_json,'$.questions[*]' "
            "columns (question varchar(140) path '$.source.question', forms JSON path '$.source.questionnaires')) fq "
            f"where fq.question is not null and (fq.question collate utf8mb4_unicode_ci not in ({questions}) or exists "
            "(select 1 from JSON_TABLE(coalesce(fq.forms,'[]'),'$[*]' columns (n varchar(140) path '$.name')) ff "
            f"where ff.n collate utf8mb4_unicode_ci not in ({forms}))))")


def template_sources_visible(doc,user=None):
    try:
        for row in json.loads(doc.rules_json).get('questions',[]):
            source=row.get('source')
            if source and (not _visible_link(QUESTION,source['question'],user) or any(
                    not _visible_link(QUESTIONNAIRE,r['name'],user) for r in source['questionnaires'])):return False
        return True
    except (ValueError,KeyError,TypeError):return False


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user
    if (ptype or permission_type or 'read') not in ('read', 'select', 'report', 'print') or not reader(user):return False
    if not all(_visible_link(dt, doc.get(field), user) for dt, field in
               (('Company', 'company'), ('Medical Department', 'department'))):return False
    if any(not _visible_link('Diagnosis', row.diagnosis, user) for row in doc.get('diagnoses', [])):return False
    privileged = broad(user) or 'Rehab Clinical Reviewer' in roles(user)
    if doc.doctype == EVENT:return bool(privileged or doc.created_by == user)
    return bool(doc.doctype in (QUESTION, QUESTIONNAIRE) and (doc.status != 'Draft' or privileged or doc.created_by == user))
