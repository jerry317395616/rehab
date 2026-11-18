import frappe
from frappe.model.document import Document


class RehabMedicalStaffRegistration(Document):
    def validate(self):
        frappe.throw("请通过新前端维护医务人员档案。")
