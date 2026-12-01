"""Current native scopes constrain every service projection and patient submission."""
from rehab.function_access import business_functions
import json
import frappe
from frappe.utils import now_datetime, get_datetime
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.patient_portal_permissions import native_scope
from rehab.patient_portal_api import deny, live, lock_grant
from rehab.patient_service_rules import CHECKIN, FORM, digest
from rehab.patient_portal_rules import text
from rehab.protocol_api import checked

TASK_FIELDS = {'name', 'patient', 'company', 'rehab_order', 'therapy_type', 'starts_at', 'ends_at', 'status', 'assigned_to', 'room', 'modified'}
ORDER_FIELDS = {'name', 'patient', 'company', 'therapy_type', 'status', 'docstatus', 'reviewed_at', 'modified'}
SESSION_FIELDS = {'name', 'patient', 'company', 'therapy_type', 'start_date', 'start_time', 'duration', 'docstatus', 'modified'}
FORM_FIELDS = {'name', 'company', 'title', 'family', 'version', 'status', 'review_due_on', 'content_json', 'content_digest',
    'created_by', 'published_by', 'published_at', 'modified'}


def operator(user=None):
    user = user or frappe.session.user
    return staff(user) and (is_manager(user) or bool({'Rehab Physician', 'Rehab Therapist', 'Rehab Nurse', 'Rehab Clinical Reviewer'} & set(business_functions(user))))


def visible(dt, name, fields, user=None):
    user = user or frappe.session.user
    return bool(staff(user) and fields_allowed(dt, set(fields), user) and _visible_link(dt, name, user))


def projection_allowed(dt, fields, user=None):
    """Code documents deliberately have no generic read permission; their narrow API
    follows the check-in reader's levels and the code field's actual metadata level.
    Secret nonce/hash are never part of a staff or patient data projection."""
    user = user or frappe.session.user
    if user == 'Administrator':
        return True
    levels = set(frappe.get_meta(CHECKIN).get_permlevel_access(permission_type='read', user=user))
    standard = {'name', 'modified', 'creation'}
    return all(k in standard or (frappe.get_meta(dt).get_field(k) and frappe.get_meta(dt).get_field(k).permlevel in levels) for k in fields)


def staff_grant(name, lock=False):
    if not staff():
        deny()
    grant = lock_grant(name) if lock else frappe.get_doc('Rehab Patient Access', name)
    if not native_scope(grant.patient, grant.company):
        deny()
    if not projection_allowed('Rehab Patient Access', {'patient', 'company', 'portal_user', 'care_contact', 'status', 'expires_on', 'granted_by'}):
        deny()
    return grant


def task_source(name, patient, company, user=None, lock=False):
    name = checked(text, name, '治疗安排编号')
    user = user or frappe.session.user
    if not native_scope(patient, company, user) or not visible('Rehab Treatment Task', name, TASK_FIELDS, user):
        deny('当前治疗安排或患者机构来源权限不足。')
    if lock:
        frappe.db.sql('select name from `tabRehab Treatment Task` where name=%s for update nowait', (name,))
    task = frappe.get_doc('Rehab Treatment Task', name, for_update=lock)
    if (task.patient, task.company) != (patient, company) or not visible('Rehab Order', task.rehab_order, ORDER_FIELDS, user):
        deny()
    if lock:
        frappe.db.sql('select name from `tabRehab Order` where name=%s for update nowait', (task.rehab_order,))
    order = frappe.get_doc('Rehab Order', task.rehab_order, for_update=lock)
    if (order.patient, order.company, order.therapy_type) != (patient, company, task.therapy_type):
        deny()
    return dict(task={k: str(task.get(k)) if task.get(k) is not None else None for k in sorted(TASK_FIELDS)},
                order={k: str(order.get(k)) if order.get(k) is not None else None for k in sorted(ORDER_FIELDS)})


def may_issue(grant, source, user=None):
    user = user or frappe.session.user
    return operator(user) and (is_manager(user) or user in (grant.care_contact, source['task']['assigned_to']))


def session_source(name, patient, company, user=None, lock=False):
    name = checked(text, name, '实际治疗记录编号')
    user = user or frappe.session.user
    if not native_scope(patient, company, user) or not visible('Therapy Session', name, SESSION_FIELDS, user):
        deny('当前账号不能读取本次实际治疗记录的全部来源字段。')
    if lock:
        frappe.db.sql('select name from `tabTherapy Session` where name=%s for update nowait', (name,))
    doc = frappe.get_doc('Therapy Session', name, for_update=lock)
    if (doc.patient, doc.company) != (patient, company) or doc.docstatus != 1:
        deny('评价仅适用于本人在本机构已提交的实际治疗记录。')
    start = get_datetime(str(doc.start_date) + ' ' + str(doc.start_time or '00:00:00'))
    if start > now_datetime():
        deny('实际治疗日期不能在未来。')
    return {k: str(doc.get(k)) if doc.get(k) is not None else None for k in sorted(SESSION_FIELDS)}


def patient_source(grant, kind, name, lock=False):
    if kind == 'task':
        return task_source(name, grant.patient, grant.company, grant.granted_by, lock)
    return session_source(name, grant.patient, grant.company, grant.granted_by, lock)


def task_view(source):
    task = source['task']
    return {k: task[k] for k in ('name', 'therapy_type', 'starts_at', 'ends_at', 'status')}


def session_view(source):
    return {k: source[k] for k in ('name', 'therapy_type', 'start_date', 'start_time', 'duration')}


def check_code_source(code, grant, lock=False, require_same=True):
    source = patient_source(grant, 'task', code.treatment_task, lock)
    issuer_source = task_source(code.treatment_task, grant.patient, grant.company, code.issued_by)
    if not may_issue(grant, issuer_source, code.issued_by):
        deny('现场签发人的当前范围或岗位已变化，请联系医院重新核对。')
    if require_same and (digest(source) != code.source_digest or digest(issuer_source) != code.source_digest):
        deny('治疗安排或医嘱已变化，请医院重新核对并签发。')
    return source


def read_form(name, user=None, lock=False):
    name = checked(text, name, '问卷版本编号')
    if not visible(FORM, name, FORM_FIELDS, user):
        deny('问卷的当前机构或字段权限不足。')
    if lock:
        frappe.db.sql(f'select name from `tab{FORM}` where name=%s for update nowait', (name,))
    doc = frappe.get_doc(FORM, name, for_update=lock)
    if not _visible_link('Company', doc.company, user or frappe.session.user) or digest(json.loads(doc.content_json)) != doc.content_digest:
        deny()
    return doc
