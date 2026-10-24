import frappe
from rehab.care_masters import RetainedDocument
from rehab.care_rules import operation


class RehabNursingEvent(RetainedDocument):
    def validate(self):
        if self.docstatus or not self.is_new() or not (operation() or "").startswith("nursing_") or self.actor!=frappe.session.user:
            frappe.throw("护理事件只能由工作台追加，不能改写。",frappe.PermissionError)
