from frappe.model.document import Document


class RehabTherapyTeamMember(Document):
    def validate(self):
        import frappe
        frappe.throw("成员明细不能单独修改，请通过治疗组维护。", frappe.PermissionError)

    def on_trash(self):
        self.validate()
