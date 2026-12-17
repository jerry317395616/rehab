import frappe
from frappe.model.document import Document


class RehabPersonnelCredential(Document):
    """Private to the personnel service."""

    def validate(self):
        frappe.throw("仅允许在人员管理中办理。", frappe.PermissionError)

    on_trash = validate
