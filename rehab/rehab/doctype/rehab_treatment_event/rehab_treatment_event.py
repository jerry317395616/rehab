import frappe
from frappe.model.document import Document
from rehab.scheduling_rules import operation


class RehabTreatmentEvent(Document):
    def validate(self):
        if self.docstatus or not self.is_new() or not operation() or self.actor != frappe.session.user:
            frappe.throw("治疗事件只能由排程服务追加，不能改写。", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("治疗事件用于追溯，不能删除。", frappe.PermissionError)

    def before_rename(self, *args, **kwargs):
        self.on_trash()

    def rename(self, *args, **kwargs):
        self.on_trash()

    def before_discard(self):
        self.on_trash()
