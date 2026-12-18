import frappe
from frappe.model.document import Document


class RehabRoomProfile(Document):
    """Private data updated with the native resource under the same lock."""

    def validate(self):
        frappe.throw("仅允许从治疗资源管理维护场地资料。", frappe.PermissionError)

    on_trash = validate
    before_rename = validate
