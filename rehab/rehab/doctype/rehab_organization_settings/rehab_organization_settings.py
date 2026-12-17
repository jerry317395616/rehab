import frappe
from frappe.model.document import Document


class RehabOrganizationSettings(Document):
    """Only the organization service may maintain this private record."""

    def validate(self):
        frappe.throw("请在机构管理中维护资料。", frappe.PermissionError)

    on_trash = validate
