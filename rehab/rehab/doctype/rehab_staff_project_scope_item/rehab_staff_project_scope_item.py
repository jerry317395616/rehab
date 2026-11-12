import frappe
from rehab.care_masters import RetainedDocument
from rehab.staff_project_scope import is_managed


class RehabStaffProjectScopeItem(RetainedDocument):
    def validate(self):
        if not is_managed(self.parent):
            frappe.throw(
                "项目对照明细不能单独修改，请通过人员项目对照功能维护。", frappe.PermissionError
            )
