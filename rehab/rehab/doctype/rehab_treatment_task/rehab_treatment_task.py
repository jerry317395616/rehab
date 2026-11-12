import frappe
from frappe.model.document import Document
from rehab.scheduling_rules import ACTIVE, operation


class RehabTreatmentTask(Document):
    def before_insert(self):
        if operation() != "schedule":
            frappe.throw("治疗任务只能通过康复治疗排程创建。", frappe.PermissionError)

    def validate(self):
        action = operation()
        if bool(self.get('native_appointment')) != bool(self.get('native_appointment_unit')):
            frappe.throw('原生预约与服务单元须同时记录。')
        if action not in ("schedule", "reschedule", "transfer", "accept", "complete", "not_completed", "cancel", "participation"):
            frappe.throw("治疗任务只能通过康复治疗排程操作。", frappe.PermissionError)
        old = self.get_doc_before_save()
        from rehab.booking_context import validate_task as validate_booking_source
        validate_booking_source(self, old, action)
        from rehab.execution_rules import SCHEMA
        if old and self.get('execution_schema')!=old.get('execution_schema'):
            if action!='accept' or old.get('execution_schema') not in (None,'',SCHEMA) or self.get('execution_schema')!=SCHEMA:
                frappe.throw('实际执行流程版本只能随本人接单确定，不能改写。',frappe.PermissionError)
        if self.is_new():
            if action != "schedule" or self.status != "Scheduled" or self.scheduled_by != frappe.session.user:
                frappe.throw("治疗任务创建信息无效。", frappe.PermissionError)
        else:
            if not old or old.status not in ACTIVE:
                frappe.throw("已关闭的治疗任务不能修改。", frappe.PermissionError)
            for key in ("rehab_order", "patient", "patient_name", "company", "department", "therapy_type",
                        "scheduled_by", "clinical_notes_snapshot", "notes", "request_key", "request_payload_digest",
                        "native_appointment", "native_appointment_unit"):
                if str(old.get(key) or "") != str(self.get(key) or ""):
                    frappe.throw("原始医嘱和排程记录不能改写。", frappe.PermissionError)
        from rehab.therapy_resources import validate_task
        validate_task(self, old, action)
        if self.docstatus:
            frappe.throw("治疗任务不支持直接提交或作废。", frappe.PermissionError)

    def before_rename(self, *args, **kwargs):
        frappe.throw("治疗任务编号用于追溯，不能重命名。", frappe.PermissionError)

    def rename(self, *args, **kwargs):
        self.before_rename()

    def on_trash(self):
        frappe.throw("治疗任务必须保留追溯记录，请使用取消操作。", frappe.PermissionError)

    def before_discard(self):
        self.on_trash()
