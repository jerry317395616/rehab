"""Append-only patient-workspace receipts, drafts and export evidence."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from frappe.model.document import Document

_writing = ContextVar('rehab_patient_operation', default=False)


@contextmanager
def controlled():
    token = _writing.set(True)
    try: yield
    finally: _writing.reset(token)


class PatientOperation(Document):
    def guard(self):
        if not _writing.get() or not self.is_new() or self.actor != frappe.session.user:
            frappe.throw('患者中心办理回执只能由受控操作追加。', frappe.PermissionError)
    before_insert = guard
    before_validate = guard

    def on_trash(self, *args, **kwargs):
        frappe.throw('患者中心办理依据、草稿版本与操作回执须保留。', frappe.PermissionError)
    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash


