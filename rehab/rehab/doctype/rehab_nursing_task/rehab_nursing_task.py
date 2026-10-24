import frappe
from rehab.care_masters import RetainedDocument
from rehab.care_rules import operation


class RehabNursingTask(RetainedDocument):
    def before_insert(self):
        if operation()!="nursing_assign":frappe.throw("护理任务只能通过康复工作台派工。",frappe.PermissionError)

    def validate(self):
        action=operation()
        if action not in ("nursing_assign","nursing_verify","nursing_cancel","nursing_not_completed","nursing_reset","nursing_execute"):
            frappe.throw("护理任务只能通过康复护理工作台操作。",frappe.PermissionError)
        if self.docstatus or self.his_check_status!="Not Connected":frappe.throw("不能伪造护理提交或 HIS 核对状态。",frappe.PermissionError)
        old=self.get_doc_before_save()
        if self.is_new():
            if action!="nursing_assign" or self.status!="Assigned" or self.assigned_by!=frappe.session.user:frappe.throw("护理派工信息无效。")
        else:
            if not old or old.status not in ("Assigned","Verified","Mismatch"):frappe.throw("已关闭护理任务不能改写。")
            for key in ("treatment_task","rehab_order","patient","patient_name","company","department","care_setting","therapy_type",
                        "assigned_to","assigned_by","requires_execution","request_key","request_payload_digest"):
                if str(old.get(key) or "")!=str(self.get(key) or ""):frappe.throw("护理派工信息不能改写。")
            if action in ("nursing_verify","nursing_execute") and self.assigned_to!=frappe.session.user:frappe.throw("仅指定护士可核对或执行。",frappe.PermissionError)
            if action=="nursing_execute" and (old.status!="Verified" or self.status!="Completed" or self.completed_by!=frappe.session.user or not self.completed_at):
                frappe.throw("护理执行须从已核对状态完成并记录执行人及时间。")
