import frappe
from frappe.model.document import Document


class RehabDepartmentProfile(Document):
    """Private data maintained transactionally by the department service."""

    def validate(self):
        frappe.throw("仅允许从部门管理维护组织资料。", frappe.PermissionError)

    on_trash = validate
