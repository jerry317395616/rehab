import frappe
from frappe.model.document import Document


class RehabPhysicianNoteReview(Document):
    def validate(self, *args, **kwargs):
        frappe.throw("病历审核意见由医生工作站记录，不可更改。", frappe.PermissionError)

    on_trash = validate
    before_rename = validate
