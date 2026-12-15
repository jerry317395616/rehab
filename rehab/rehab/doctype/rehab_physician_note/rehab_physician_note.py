"""Only the dedicated clinical action may append a physician chart version."""

from contextvars import ContextVar
import frappe
from frappe.model.document import Document

inserting = ContextVar("rehab_note_insert", default=False)


def deny():
    frappe.throw("病历版本只允许通过医生工作站追加。", frappe.PermissionError)


class RehabPhysicianNote(Document):
    def validate(self):
        if not self.is_new() or not inserting.get() or self.author != frappe.session.user:
            deny()

    def on_trash(self):
        deny()

    def before_rename(self, *args, **kwargs):
        deny()
