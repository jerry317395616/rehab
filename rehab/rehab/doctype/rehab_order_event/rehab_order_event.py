import frappe
from frappe.model.document import Document
from rehab.state import is_trusted_transition


class RehabOrderEvent(Document):
    def before_insert(self):
        if not is_trusted_transition():
            frappe.throw("流程记录仅由服务端生成。", frappe.PermissionError)

    def validate(self):
        if not self.is_new() or not is_trusted_transition():
            frappe.throw("流程记录不可修改。", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("流程记录不可删除。", frappe.PermissionError)

    def before_discard(self):
        frappe.throw("流程记录不可丢弃。", frappe.PermissionError)

    def before_rename(self, old, new, merge=False):
        frappe.throw("流程记录不可重命名或合并。", frappe.PermissionError)

    def rename(self, *args, **kwargs):
        frappe.throw("流程记录不可重命名或合并。", frappe.PermissionError)

