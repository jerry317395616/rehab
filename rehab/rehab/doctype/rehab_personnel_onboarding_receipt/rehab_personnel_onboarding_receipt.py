"""Private immutable receipt for a successfully committed personnel registration."""
from contextvars import ContextVar

import frappe
from frappe.model.document import Document

recording = ContextVar("rehab_personnel_onboarding_receipt", default=False)


class RehabPersonnelOnboardingReceipt(Document):
    def validate(self):
        if not recording.get() or not self.is_new():
            self._deny()

    def _deny(self, *args, **kwargs):
        frappe.throw("人员办理回执由系统保留。", frappe.PermissionError)

    on_trash = before_rename = before_cancel = _deny
