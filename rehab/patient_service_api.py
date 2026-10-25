"""Shared retained service helpers; no whitelisted generic dispatcher."""
import json
import frappe
from frappe.utils import now_datetime
from rehab.screening_rules import screening_operation
from rehab.patient_service_rules import EVENT, canonical, digest
from rehab.patient_portal_api import deny
from rehab.protocol_permissions import fields_allowed


def save(doc):
    with screening_operation('patient-service-actions'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def event(doc, action, detail):
    return save(frappe.get_doc(dict(doctype=EVENT, reference_doctype=doc.doctype, reference_name=doc.name,
        patient=doc.get('patient'), company=doc.company, actor=frappe.session.user, action=action,
        event_time=now_datetime(), detail=detail,
        content_digest=doc.get('answers_digest') or doc.get('content_digest') or doc.get('source_digest'))))


def lock(doctype, name):
    frappe.db.sql(f'select name from `tab{doctype}` where name=%s for update nowait', (name,))
    return frappe.get_doc(doctype, name, for_update=True)


def previous(doctype, key, payload):
    row = frappe.db.get_value(doctype, {'request_key': key}, ['name', 'request_digest'], as_dict=True)
    if row and row.request_digest != payload:
        frappe.throw('此请求编号已用于不同内容，请刷新后重新操作。')
    return frappe.get_doc(doctype, row.name) if row else None


def require_fields(doctype, fields, user=None):
    if not fields_allowed(doctype, set(fields), user):
        deny('当前账号不能读取此服务记录需要的全部字段。')


def history(doc):
    require_fields(EVENT, {'reference_doctype', 'reference_name', 'actor', 'action', 'event_time', 'detail'})
    return frappe.get_list(EVENT, filters={'reference_doctype': doc.doctype, 'reference_name': doc.name},
        fields=['name', 'actor', 'action', 'event_time', 'detail'], order_by='creation desc,name desc', limit_page_length=100)


def policy_check(expected, actual, confirmed):
    from rehab.protocol_api import checked
    from rehab.patient_service_rules import consent
    checked(consent, confirmed)
    if digest(expected) != actual:
        frappe.throw('本次操作的同意说明已变化，请重新阅读。')
