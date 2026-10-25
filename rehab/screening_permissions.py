import json
import frappe
from rehab.assessment_api import _visible_link, _query_for
from rehab.knowledge_permissions import staff, reviewer
from rehab.permissions import is_manager
from rehab.protocol_permissions import fields_allowed, ASSIGNMENT_FIELDS
from rehab.screening_rules import RULE, CASE, EVENT, BATCH
from rehab.screening_sources import allowed, admission_scope


def rule_query(user=None):
    user = user or frappe.session.user
    if not staff(user):return '1=0'
    try:
        return f'`tab{RULE}`.company in ({_query_for("Company",user)})'
    except frappe.PermissionError:return '1=0'


def case_query(user=None):
    user = user or frappe.session.user
    if not staff(user):return '1=0'
    clauses = []
    for row in frappe.get_all(RULE, fields=['name', 'company', 'content_json'], limit_page_length=10001):
        value = json.loads(row.content_json)
        if not allowed(value, user):continue
        t = f'`tab{CASE}`'
        scope = (f"({t}.rule={frappe.db.escape(row.name)} and {t}.company={frappe.db.escape(row.company)} "
                 f"and {t}.inpatient_record in ({admission_scope(value,user)}) and exists "
                 f"(select 1 from `tabInpatient Record` ci where ci.name={t}.inpatient_record and ci.patient={t}.patient and ci.company={t}.company))")
        if value['vitals']:
            try:
                scope = scope[:-1] + f" and (coalesce({t}.source_vital,'')='' or exists (select 1 from `tabVital Signs` sv where sv.name={t}.source_vital and sv.name in ({_query_for('Vital Signs',user)}) and sv.patient={t}.patient and sv.company={t}.company and sv.inpatient_record={t}.inpatient_record)))"
            except frappe.PermissionError:continue
        clauses.append(scope)
    # Fail closed instead of silently showing a misleading partial rule scope.
    if len(clauses) > 10000:return '1=0'
    return '(' + ' or '.join(clauses) + ')' if clauses else '1=0'


def batch_query(user=None):
    user = user or frappe.session.user
    if not staff(user) or not fields_allowed('Rehab Assessment Task', ASSIGNMENT_FIELDS, user):return '1=0'
    try:
        t = f'`tab{BATCH}`'
        return (f"{t}.status='Applied' and JSON_LENGTH({t}.cases_json)=(select count(*) from `tab{CASE}` bc "
                f"where bc.name in ({_query_for(CASE,user)}) and JSON_CONTAINS({t}.cases_json,JSON_QUOTE(bc.name))) "
                f"and JSON_LENGTH({t}.tasks_json)=(select count(*) from `tabRehab Assessment Task` bt where bt.name in ({_query_for('Rehab Assessment Task',user)}) "
                f"and JSON_CONTAINS({t}.tasks_json,JSON_QUOTE(bt.name)))")
    except frappe.PermissionError:return '1=0'


def event_query(user=None):
    user = user or frappe.session.user
    if not staff(user):return '1=0'
    try:
        t = f'`tab{EVENT}`'
        case_scope=f"{t}.screening_case in ({_query_for(CASE,user)})" if fields_allowed(CASE,{'review_note'},user) else '1=0'
        try:
            vital_scope=f"exists (select 1 from `tabVital Signs` ev inner join `tab{CASE}` ec on ec.name={t}.screening_case where ev.name={t}.source_vital and ev.name in ({_query_for('Vital Signs',user)}) and ev.patient=ec.patient and ev.company=ec.company and ev.inpatient_record=ec.inpatient_record)"
        except frappe.PermissionError:vital_scope='1=0'
        return f"({t}.rule in ({_query_for(RULE,user)}) and (coalesce({t}.screening_case,'')='' or ({case_scope})) and (coalesce({t}.source_vital,'')='' or ({vital_scope})))"
    except frappe.PermissionError:return '1=0'


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    user = user or frappe.session.user; ptype = permission_type or ptype or 'read'
    if ptype not in ('read', 'select') or not staff(user):return False
    if doc.doctype == RULE:return _visible_link('Company', doc.company, user)
    if doc.doctype == CASE:
        rule = frappe.get_doc(RULE, doc.rule)
        if not _visible_link(RULE, rule.name, user) or not allowed(json.loads(rule.content_json), user):return False
        if not _visible_link('Inpatient Record', doc.inpatient_record, user):return False
        ip = frappe.get_doc('Inpatient Record', doc.inpatient_record)
        if (ip.patient, ip.company) != (doc.patient, doc.company):return False
        if not all(not name or _visible_link(dt,name,user) for dt,name in (('Patient',ip.patient),('Company',ip.company),('Medical Department',ip.medical_department))):return False
        if doc.source_vital:
            if not _visible_link('Vital Signs',doc.source_vital,user):return False
            v=frappe.get_doc('Vital Signs',doc.source_vital)
            if (v.patient,v.company,v.inpatient_record)!=(doc.patient,doc.company,doc.inpatient_record):return False
        return True
    if doc.doctype == EVENT:
        if not _visible_link(RULE,doc.rule,user) or (doc.screening_case and (not fields_allowed(CASE,{'review_note'},user) or not _visible_link(CASE,doc.screening_case,user))):return False
        if doc.source_vital:
            if not doc.screening_case or not _visible_link('Vital Signs',doc.source_vital,user):return False
            case=frappe.get_doc(CASE,doc.screening_case);v=frappe.get_doc('Vital Signs',doc.source_vital)
            if (v.patient,v.company,v.inpatient_record)!=(case.patient,case.company,case.inpatient_record):return False
        return True
    if doc.doctype == BATCH:
        return doc.status == 'Applied' and fields_allowed('Rehab Assessment Task',ASSIGNMENT_FIELDS,user) and all(_visible_link(CASE,n,user) for n in json.loads(doc.cases_json)) and all(_visible_link('Rehab Assessment Task',n,user) for n in json.loads(doc.tasks_json))
    return False
