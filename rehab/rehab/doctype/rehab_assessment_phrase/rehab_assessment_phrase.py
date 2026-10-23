import frappe
from frappe.model.document import Document

from rehab.assessment_rules import validate_note
from rehab.permissions import is_manager


class RehabAssessmentPhrase(Document):
    def validate(self):
        if not is_manager():
            frappe.throw("只有康复管理员可以维护评估话术。", frappe.PermissionError)
        try:
            self.title = validate_note(self.title or "", "话术标题", required=True, maximum=140)
            self.content = validate_note(self.content or "", "话术内容", required=True, maximum=10000)
        except ValueError as error:
            frappe.throw(str(error))
        if self.kind not in ("Conclusion", "Recommendation"):
            frappe.throw("请选择结论或建议话术。")

    def on_trash(self):
        if not is_manager():
            frappe.throw("只有康复管理员可以删除评估话术。", frappe.PermissionError)
