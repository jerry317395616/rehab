from rehab.function_access import business_functions
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _query_for
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_permissions import base_query, native_scope
from rehab.patient_service_rules import CODE, CHECKIN, FORM, RESPONSE, EVENT
from rehab.patient_service_sources import TASK_FIELDS, ORDER_FIELDS, SESSION_FIELDS, FORM_FIELDS, task_source, session_source


def form_query(user=None):
    user = user or frappe.session.user
    if not staff(user):
        return '1=0'
    try:
        q = f'`tab{FORM}`.company in ({_query_for("Company", user)})'
        if not is_manager(user) and 'Rehab Auditor' not in business_functions(user):
            q += f" and `tab{FORM}`.status in ('Published','Superseded','Withdrawn')"
        return q
    except frappe.PermissionError:
        return '1=0'


def code_query(user=None):
    return '1=0'


def checkin_query(user=None):
    user = user or frappe.session.user
    if not staff(user) or not fields_allowed('Rehab Treatment Task', TASK_FIELDS, user) or not fields_allowed('Rehab Order', ORDER_FIELDS, user):
        return '1=0'
    try:
        return base_query(user, CHECKIN) + f' and `tab{CHECKIN}`.treatment_task in ({_query_for("Rehab Treatment Task", user)}) and exists (select 1 from `tabRehab Treatment Task` vt inner join `tabRehab Order` vo on vo.name=vt.rehab_order and vo.patient=vt.patient and vo.company=vt.company and vo.therapy_type=vt.therapy_type where vt.name=`tab{CHECKIN}`.treatment_task and vt.patient=`tab{CHECKIN}`.patient and vt.company=`tab{CHECKIN}`.company and vo.name in ({_query_for("Rehab Order", user)}))'
    except frappe.PermissionError:
        return '1=0'


def response_query(user=None):
    user = user or frappe.session.user
    if not staff(user) or not fields_allowed('Therapy Session', SESSION_FIELDS, user) or not fields_allowed(FORM, FORM_FIELDS, user):
        return '1=0'
    try:
        return base_query(user, RESPONSE) + f' and `tab{RESPONSE}`.therapy_session in ({_query_for("Therapy Session", user)}) and `tab{RESPONSE}`.feedback_form in ({_query_for(FORM, user)}) and exists (select 1 from `tabTherapy Session` vs where vs.name=`tab{RESPONSE}`.therapy_session and vs.patient=`tab{RESPONSE}`.patient and vs.company=`tab{RESPONSE}`.company and vs.docstatus=1 and timestamp(vs.start_date,coalesce(vs.start_time,"00:00:00"))<={frappe.db.escape(str(now_datetime()))})'
    except frappe.PermissionError:
        return '1=0'


def event_query(user=None):
    user = user or frappe.session.user
    if not staff(user):
        return '1=0'
    clauses = []
    for dt in (FORM, CHECKIN, RESPONSE):
        try:
            clauses.append(f"(`tab{EVENT}`.reference_doctype={frappe.db.escape(dt)} and `tab{EVENT}`.reference_name in ({_query_for(dt,user)}))")
        except frappe.PermissionError:
            continue
    return '(' + ' or '.join(clauses) + ')' if clauses else '1=0'


def permission(doc, ptype=None, user=None, permission_type=None, **kw):
    user = user or frappe.session.user
    if (ptype or permission_type or 'read') not in ('read', 'select') or not staff(user) or doc.doctype == CODE:
        return False
    if doc.doctype == FORM:
        from rehab.assessment_api import _visible_link
        return bool(_visible_link('Company', doc.company, user) and (is_manager(user) or 'Rehab Auditor' in business_functions(user) or doc.status in ('Published', 'Superseded', 'Withdrawn')))
    if doc.doctype == EVENT:
        if doc.reference_doctype not in (FORM, CHECKIN, RESPONSE):
            return False
        from rehab.assessment_api import _visible_link
        return _visible_link(doc.reference_doctype, doc.reference_name, user)
    if not native_scope(doc.patient, doc.company, user):
        return False
    try:
        if doc.doctype == CHECKIN:
            task_source(doc.treatment_task, doc.patient, doc.company, user)
            return True
        if doc.doctype == RESPONSE:
            session_source(doc.therapy_session, doc.patient, doc.company, user)
            from rehab.patient_service_sources import read_form
            read_form(doc.feedback_form, user)
            return True
    except frappe.PermissionError:
        return False
    return False
