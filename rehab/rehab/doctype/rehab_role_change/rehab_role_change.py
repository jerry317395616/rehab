"""Append-only audit, never a general document editor."""
import frappe
from frappe.model.document import Document


class RehabRoleChange(Document):
    def validate(self):
        frappe.throw("岗位记录只允许由授权流程写入。", frappe.PermissionError)

    on_trash = validate
    before_rename = validate
