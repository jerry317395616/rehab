from contextvars import ContextVar

import frappe
from frappe.model.document import Document

_saving = ContextVar("rehab_outpatient_followup_save", default=None)


def persist(doc):
    token = _saving.set(doc)
    try:
        if doc.is_new():
            doc.insert(ignore_permissions=True)
        else:
            doc.save(ignore_permissions=True)
    finally:
        _saving.reset(token)


class RehabOutpatientFollowup(Document):
    def validate(self):
        if _saving.get() is not self or self.docstatus:
            frappe.throw("请通过医生站办理门诊随访。", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("请保留随访历史，通过计划办理停止联系。", frappe.PermissionError)

    def before_rename(self, *args, **kwargs):
        self.on_trash()
