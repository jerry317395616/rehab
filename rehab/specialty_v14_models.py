"""Internal DocTypes for V14. Generic Desk, REST and sharing have no access."""
from contextlib import contextmanager
from contextvars import ContextVar
import json

import frappe
from frappe.model.document import Document

from rehab.assessment_rules import digest

RECORD = 'Rehab Specialty Record'
EVENT = 'Rehab Specialty Event'
OPERATION = 'Rehab Specialty Operation'
SEGMENT = 'Rehab Specialty Segment'
PRIVATE_TYPES = (RECORD, EVENT, OPERATION, SEGMENT)
IMMUTABLE = ('kind', 'menu_code', 'company', 'department', 'patient', 'encounter_key', 'episode',
             'source_doctype', 'source_name', 'project_key', 'subject_key', 'parent_key', 'owner_actor',
             'previous_key', 'binding_key')
_write = ContextVar('rehab_specialty_internal_write', default=False)


@contextmanager
def controlled():
    token = _write.set(True)
    try:
        yield
    finally:
        _write.reset(token)


def permission(*args, **kwargs):
    return False


def no_query(user=None):
    return '1=0'


def deny_sharing(doc, method=None):
    if doc.get('share_doctype') in PRIVATE_TYPES:
        frappe.throw('专科与科研数据须通过专用授权入口访问。', frappe.PermissionError)


class SpecialtyRecord(Document):
    def validate(self):
        if not _write.get():
            frappe.throw('专科记录须经本人受控流程办理。', frappe.PermissionError)
        value = json.loads(self.content_json)
        if not isinstance(value, dict) or digest(value) != self.content_digest:
            frappe.throw('专科记录摘要不一致。')
        old = self.get_doc_before_save()
        if old:
            if any((self.get(key) or '') != (old.get(key) or '') for key in IMMUTABLE):
                frappe.throw('不能更换专科业务的患者、任务、研究编码或原版本。')
        elif self.owner_actor != frappe.session.user:
            frappe.throw('不能代写专科记录作者。', frappe.PermissionError)

    def on_trash(self, *args, **kwargs):
        frappe.throw('专科与科研依据须保留。', frappe.PermissionError)

    before_cancel = before_rename = before_discard = on_trash


class SpecialtyAppend(Document):
    def validate(self):
        if not _write.get() or not self.is_new() or self.actor != frappe.session.user:
            frappe.throw('专科事件、原始片段及回执仅允许受控追加。', frappe.PermissionError)

    on_trash = before_rename = before_cancel = before_discard = SpecialtyRecord.on_trash
