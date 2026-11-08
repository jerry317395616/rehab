"""Append-only local software ledger; never an external hospital statement."""
import frappe
from frappe.model.document import Document
from rehab.adapter_proof_models import _operation


class DemoHISEntry(Document):
    def allowed(self):
        if self.docstatus or _operation.get()!='demo-his':frappe.throw('沙盒流水只能从原费用请求生成。',frappe.PermissionError)
    before_insert=allowed
    before_validate=allowed
    def validate(self):
        self.allowed()
        if not self.is_new():frappe.throw('沙盒流水须保留，不可覆盖。',frappe.PermissionError)
        from rehab.demo_his_provider import verify_entry
        verify_entry(self,creating=True)
    def on_trash(self,*args,**kwargs):frappe.throw('沙盒收付流水须保留原请求和冲正历史。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
