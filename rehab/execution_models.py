import frappe
from frappe.model.document import Document
from rehab.execution_rules import action

class Preserved(Document):
    def on_trash(self,*args,**kwargs):frappe.throw('实际执行记录必须保留，不能删除、改名或作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash

class TreatmentExecution(Preserved):
    def validate(self):
        if self.docstatus:frappe.throw('实际执行流水不能直接提交或作废。',frappe.PermissionError)
        if self.is_new():
            if action()!='start' or self.status!='Running' or self.actor!=frappe.session.user or self.get('medical_template_snapshot'):
                frappe.throw('实际开始只能通过本人现场核验入口保存。',frappe.PermissionError)
            return
        old=self.get_doc_before_save()
        if not old or old.status!='Running' or action() not in ('end','interrupt') or self.actor!=frappe.session.user or self.status!=('Ended' if action()=='end' else 'Interrupted'):
            frappe.throw('只有原执行人可以登记本次执行的结束或中断。',frappe.PermissionError)
        mutable={'status','actual_end','ended_recorded_at','end_time_source','end_entry_reason','amount','unit','result','reaction','clinical_notice','end_request_key','end_request_digest','medical_template_snapshot'}
        for df in self.meta.fields:
            if df.fieldtype in ('Section Break','Column Break','Tab Break') or df.fieldname in mutable:continue
            if str(old.get(df.fieldname) or '')!=str(self.get(df.fieldname) or ''):
                frappe.throw('原始执行身份、核验依据及实际开始不可覆盖。',frappe.PermissionError)

class ExecutionObservation(Preserved):
    def validate(self):
        if not self.is_new() or action()!='observe' or self.actor!=frappe.session.user or self.docstatus:
            frappe.throw('过程观察只能由本人追加保存，不能覆盖。',frappe.PermissionError)
